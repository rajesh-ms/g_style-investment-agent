"""Read-only tool selection through the local Copilot bridge.

At call time use RESEARCH_COPILOT_KEY_FILE if configured, otherwise
%LOCALAPPDATA%/copilot-codex-bridge/local-key. No account credentials.
"""

from contextlib import closing, suppress
from http.client import HTTPConnection, HTTPException
import json
from math import isfinite
import os
from pathlib import Path
from socket import SHUT_RDWR
from threading import Timer
from time import monotonic

_READ = "read_saved_evidence"


class ProviderError(RuntimeError):
    """A bridge failure safe to report without request or response details."""


class MalformedToolOutput(ProviderError):
    """The returned JSON or tool selection was malformed."""


class ProviderTimeout(ProviderError):
    """The bridge request exceeded its deadline."""


def _selection_parameters() -> dict:
    return {
        "type": "object",
        "properties": {
            "kind": {
                "type": "string",
                "enum": ["figures", "calculation", "sources", "management_explanation", "unsupported"],
            },
        },
        "required": ["kind"],
        "additionalProperties": False,
    }


def tool_payload(question: str, *, prompt: str, model: str) -> dict:
    """Preview the complete outbound body without accessing credentials."""
    return _payload(model, prompt, question, _READ, _selection_parameters())


def _payload(model: str, prompt: str, question: str, name: str, parameters: dict) -> dict:
    return {
        "model": model,
        "store": False,
        "stream": False,
        "instructions": prompt,
        "input": [{"role": "user", "content": [{"type": "input_text", "text": question}]}],
        "tools": [{
            "type": "function",
            "name": name,
            "description": "Select the requested read-only research operation.",
            "strict": True,
            "parameters": parameters,
        }],
        "tool_choice": "required",
    }


def _unique_fields(pairs: list) -> dict:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise MalformedToolOutput("Duplicate provider fields.")
    return fields


def _decode(data: str | bytes) -> dict:
    try:
        value = json.loads(data, object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError):
        raise MalformedToolOutput("Invalid provider JSON.") from None
    if not isinstance(value, dict):
        raise MalformedToolOutput("Expected a provider object.")
    return value


def _arguments(result: dict, name: str) -> dict:
    if (
        result.get("status") != "completed"
        or result.get("error") is not None
        or not isinstance(result.get("output"), list)
        or not all(isinstance(item, dict) for item in result["output"])
    ):
        raise ProviderError("Invalid provider response.")
    calls = [item for item in result["output"] if item.get("type") != "reasoning"]
    if len(calls) != 1:
        raise MalformedToolOutput("Expected exactly one tool call.")
    call = calls[0]
    if (
        call.get("type") != "function_call"
        or call.get("name") != name
        or call.get("status", "completed") != "completed"
        or not isinstance(call.get("arguments"), str)
        or call.keys() - {"id", "call_id", "status", "type", "name", "arguments"}
    ):
        raise MalformedToolOutput("Invalid provider tool call.")
    return _decode(call["arguments"])


def select_tool(question: str, *, prompt: str, model: str, timeout: float) -> dict:
    selection = call_tool(
        model=model, prompt=prompt, question=question, name=_READ,
        parameters=_selection_parameters(), timeout=timeout,
    )
    return {"kind": selection["arguments"]["kind"], "usage": selection["usage"]}


def _local_key() -> str:
    override = os.environ.get("RESEARCH_COPILOT_KEY_FILE")
    if override:
        path = Path(override)
    elif override is None and (root := os.environ.get("LOCALAPPDATA")):
        path = Path(root) / "copilot-codex-bridge" / "local-key"
    else:
        raise ProviderError("Local provider key is not configured.")
    try:
        key = path.read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        raise ProviderError("Local provider key unavailable.") from None
    if not key or not all("!" <= char <= "~" for char in key):
        raise ProviderError("Invalid local provider key.")
    return key


def _post(payload: dict, timeout: float) -> dict:
    deadline = monotonic() + timeout
    headers = {"Authorization": f"Bearer {_local_key()}", "Content-Type": "application/json"}
    # A direct connection never consults proxy settings or follows a Location.
    try:
        with closing(HTTPConnection("127.0.0.1", 4142, timeout=timeout)) as connection:
            connection.connect()
            # A socket timeout limits idle time, not the length of a stream.
            # Retain the socket even if getresponse detaches it on Connection: close.
            sock = connection.sock
            def cancel():
                with suppress(OSError):
                    sock.shutdown(SHUT_RDWR)

            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError
            timer = Timer(remaining, cancel)
            timer.daemon = True
            timer.start()
            try:
                connection.request("POST", "/v1/responses", json.dumps(payload), headers)
                with connection.getresponse() as response:
                    if response.status != 200:
                        raise ProviderError("Provider rejected the request.")
                    data = response.read()
                    if monotonic() >= deadline:
                        raise TimeoutError
                    return _decode(data)
            finally:
                timer.cancel()
    except TimeoutError:
        raise ProviderTimeout("Provider timed out.") from None
    except (OSError, HTTPException):
        if monotonic() >= deadline:
            raise ProviderTimeout("Provider timed out.") from None
        raise ProviderError("Provider unavailable.") from None


def _tokens(usage: dict | None) -> int | None:
    if usage is None:
        return None
    if not isinstance(usage, dict):
        raise ProviderError("Invalid provider usage.")
    total = usage.get("total_tokens")
    if total is not None and (type(total) is not int or total < 0):
        raise ProviderError("Invalid provider token count.")
    return total


def _matches(value: object, schema: dict) -> bool:
    """Check the closed, server-supplied tool schema, including nested reference enums."""
    kind = schema.get("type")
    constraints = schema.keys() - {"type", "description", "title"}
    if kind == "object":
        fields = schema.get("properties", {})
        return (
            isinstance(value, dict)
            and constraints <= {"properties", "required", "additionalProperties"}
            and schema.get("additionalProperties") is False
            and set(schema.get("required", [])) == fields.keys()
            and value.keys() == fields.keys()
            and all(_matches(item, fields[key]) for key, item in value.items())
        )
    if kind == "array":
        return (
            isinstance(value, list)
            and constraints == {"items"}
            and all(_matches(item, schema["items"]) for item in value)
        )
    types = {"string": str, "boolean": bool, "integer": int, "null": type(None)}
    return (
        isinstance(kind, str)
        and type(value) is types.get(kind)
        and constraints <= {"enum", "const"}
        and ("enum" not in schema or value in schema["enum"])
        and ("const" not in schema or value == schema["const"])
    )


def call_tool(
    *, model: str, prompt: str, question: str, name: str, parameters: dict, timeout: float,
) -> dict:
    """Request one selection, never execute it.

    Supply a closed object with all fields required. Fields may be nested
    objects, arrays, or string/boolean/integer/null scalars with enum or const.
    """
    if not isfinite(timeout) or timeout <= 0:
        raise ProviderError("Invalid provider timeout.")
    payload = _payload(model, prompt, question, name, parameters)
    start = monotonic()
    result = _post(payload, timeout)
    elapsed = int((monotonic() - start) * 1000)
    arguments = _arguments(result, name)
    if not _matches(arguments, parameters):
        raise MalformedToolOutput("Invalid provider arguments.")
    return {
        "arguments": arguments,
        "usage": {
            "calls": 1,
            "tokens": _tokens(result.get("usage")),
            "latency_ms": elapsed,
            "cost": None,
        },
    }
