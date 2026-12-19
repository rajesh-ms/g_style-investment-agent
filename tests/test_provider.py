import io
import json
import os
from pathlib import Path
import socket
from threading import Event, Thread
from time import monotonic
from unittest.mock import Mock

import pytest

from research import provider


QUESTION = "Why did EXAMPLE-02's margin change?"
OPTIONS = {"model": "example-model", "prompt": "Choose a read-only operation."}
CALL = {
    "type": "function_call",
    "name": "read_saved_evidence",
    "arguments": '{"kind":"management_explanation"}',
    "call_id": "example-call",
    "status": "completed",
}


@pytest.fixture(autouse=True)
def bridge(monkeypatch):
    """Keep HTTP framing real, with no filesystem or network I/O."""
    monkeypatch.setattr(os, "environ", {"LOCALAPPDATA": "example-local", "HTTP_PROXY": "http://invalid"})
    key = Mock(return_value="example-key\n")
    monkeypatch.setattr(Path, "read_text", lambda path, **kwargs: key(path))
    wire = io.BytesIO()
    sock = Mock()
    sock.sendall.side_effect = wire.write
    connect = Mock(return_value=sock)
    monkeypatch.setattr(socket, "create_connection", connect)

    def respond(body, status=200):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        redirect = "Location: http://invalid/\r\n" if status == 307 else ""
        headers = f"HTTP/1.1 {status} Test\r\n{redirect}Content-Length: {len(data)}\r\n\r\n"
        sock.makefile.return_value = io.BytesIO(headers.encode() + data)

    return respond, wire, connect, key


def test_preview_exposes_only_the_question_instructions_and_closed_tool(bridge):
    body = provider.tool_payload(QUESTION, **OPTIONS)
    _, wire, _, key = bridge
    assert not key.called and not wire.getvalue()
    description = body["tools"][0]["description"]
    assert isinstance(description, str) and description.strip()
    assert body == {
        "model": "example-model",
        "store": False,
        "stream": False,
        "instructions": "Choose a read-only operation.",
        "input": [{"role": "user", "content": [{"type": "input_text", "text": QUESTION}]}],
        "tools": [{
            "type": "function",
            "name": "read_saved_evidence",
            "description": description,
            "strict": True,
            "parameters": {
                "type": "object",
                "properties": {"kind": {"type": "string", "enum": [
                    "figures", "calculation", "sources", "management_explanation", "unsupported",
                ]}},
                "required": ["kind"],
                "additionalProperties": False,
            },
        }],
        "tool_choice": "required",
    }


def test_selection_sends_preview_to_loopback_and_retains_only_kind_and_usage(bridge):
    respond, wire, connect, key = bridge
    respond({
        "status": "completed",
        "output": [{"type": "reasoning", "summary": ["discard"]}, CALL],
        "usage": {"total_tokens": 37, "cost": 99},
    })
    result = provider.select_tool(QUESTION, **OPTIONS, timeout=2.5)

    assert connect.call_count == 1
    assert connect.call_args.args[:2] == (("127.0.0.1", 4142), 2.5)
    key.assert_called_once_with(Path("example-local/copilot-codex-bridge/local-key"))
    headers, body = wire.getvalue().split(b"\r\n\r\n")
    assert headers.startswith(b"POST /v1/responses HTTP/1.1\r\n")
    assert b"Authorization: Bearer example-key" in headers
    assert b"Content-Type: application/json" in headers
    assert json.loads(body) == provider.tool_payload(QUESTION, **OPTIONS)
    elapsed = result["usage"]["latency_ms"]
    assert type(elapsed) is int and elapsed >= 0
    assert result == {
        "kind": "management_explanation",
        "usage": {"calls": 1, "tokens": 37, "latency_ms": elapsed, "cost": None},
    }


@pytest.mark.parametrize("response", [
    {"status": "incomplete", "output": [CALL]},
    {"status": "completed", "error": {"message": "example-private"}, "output": [CALL]},
    {"status": "completed", "output": [None]},
])
def test_failed_provider_response_is_not_a_malformed_selection(bridge, response):
    respond, *_ = bridge
    respond(response)
    with pytest.raises(provider.ProviderError) as failure:
        provider.select_tool(QUESTION, **OPTIONS, timeout=1)
    assert not isinstance(failure.value, provider.MalformedToolOutput)
    assert "example-private" not in str(failure.value)


@pytest.mark.parametrize("response", [
    b"not JSON: example-private",
    [],
    {"status": "completed", "output": []},
    {"status": "completed", "output": [CALL, CALL]},
    {"status": "completed", "output": [CALL, {"type": "message", "text": "example-private"}]},
    {"status": "completed", "output": [CALL | {"name": "edit_run"}]},
    {"status": "completed", "output": [CALL | {"type": "message"}]},
    {"status": "completed", "output": [CALL | {"status": "in_progress"}]},
    {"status": "completed", "output": [CALL | {"run_id": "invented"}]},
])
def test_only_one_completed_read_call_is_accepted(bridge, response):
    respond, *_ = bridge
    respond(response)
    with pytest.raises(provider.MalformedToolOutput) as failure:
        provider.select_tool(QUESTION, **OPTIONS, timeout=1)
    assert "example-private" not in str(failure.value)


@pytest.mark.parametrize("arguments", [
    '{"kind":"sources","run_id":"invented"}',
    '{"kind":"sources","evidence_id":"invented"}',
    '{"kind":"edit_parent","kind":"sources"}',
    '{"kind":"example-private"}',
    '{"kind":["sources"]}',
    '{"kind":null}',
    '{}',
    '[]',
    'invalid example-private',
    {"kind": "sources"},
    None,
])
def test_selection_rejects_anything_but_one_allowed_kind(bridge, arguments):
    respond, *_ = bridge
    respond({"status": "completed", "output": [CALL | {"arguments": arguments}],
             "usage": {"total_tokens": 2}})
    with pytest.raises(provider.MalformedToolOutput) as failure:
        provider.select_tool(QUESTION, **OPTIONS, timeout=1)
    assert "example-private" not in str(failure.value)


COMPARISON = {
    "type": "object",
    "properties": {"claim": {"type": "string", "enum": ["claim-a", "claim-b"]}},
    "required": ["claim"],
    "additionalProperties": False,
}


def test_comparison_uses_supplied_tool_and_reports_unknown_tokens(bridge):
    respond, wire, *_ = bridge
    respond({"status": "completed", "output": [{
        "type": "function_call", "name": "challenge", "arguments": '{"claim":"claim-b"}',
    }]})
    result = provider.call_tool(
        model="example-peer", prompt="Challenge one claim.", question="Which claim?",
        name="challenge", parameters=COMPARISON, timeout=3,
    )
    payload = json.loads(wire.getvalue().split(b"\r\n\r\n")[1])
    tool, = payload["tools"]
    assert tool["name"] == "challenge" and tool["strict"] is True
    assert tool["parameters"] == COMPARISON
    assert payload["model"] == "example-peer"
    assert payload["instructions"] == "Challenge one claim."
    assert payload["input"][0]["content"][0]["text"] == "Which claim?"
    assert result == {
        "arguments": {"claim": "claim-b"},
        "usage": {"calls": 1, "tokens": None, "latency_ms": result["usage"]["latency_ms"], "cost": None},
    }


@pytest.mark.parametrize("failure", [307, 500, TimeoutError("example-key"), OSError("example-key")])
def test_transport_failure_is_safe_without_redirect_retry_or_fallback(bridge, failure, caplog):
    respond, _, connect, _ = bridge
    if isinstance(failure, int):
        respond({"status": "completed", "output": [CALL]}, status=failure)
    else:
        connect.side_effect = failure
    with pytest.raises(provider.ProviderError) as error:
        provider.select_tool(QUESTION, **OPTIONS, timeout=1)
    assert not isinstance(error.value, provider.MalformedToolOutput)
    assert isinstance(error.value, provider.ProviderTimeout) == isinstance(failure, TimeoutError)
    assert connect.call_count == 1
    assert "example-key" not in str(error.value) + caplog.text
    assert QUESTION not in str(error.value) + caplog.text


def test_explicit_local_key_file_takes_precedence_at_call_time(bridge):
    respond, _, _, key = bridge
    preview = provider.tool_payload(QUESTION, **OPTIONS)
    os.environ["RESEARCH_COPILOT_KEY_FILE"] = "example-config/other-key"
    respond({"status": "completed", "output": [CALL]})
    provider.select_tool(QUESTION, **OPTIONS, timeout=1)
    key.assert_called_once_with(Path("example-config/other-key"))
    assert provider.tool_payload(QUESTION, **OPTIONS) == preview


@pytest.mark.parametrize("value", [None, FileNotFoundError("example-private"), " \n", "bad\r\nkey"])
def test_invalid_local_auth_stops_before_connecting(bridge, value):
    respond, _, connect, key = bridge
    respond({"status": "completed", "output": [CALL]})
    if value is None:
        del os.environ["LOCALAPPDATA"]
    elif isinstance(value, Exception):
        os.environ["RESEARCH_COPILOT_KEY_FILE"] = "example-private"
        key.side_effect = value
    else:
        key.return_value = value
    with pytest.raises(provider.ProviderError) as error:
        provider.select_tool(QUESTION, **OPTIONS, timeout=1)
    assert "example-private" not in str(error.value)
    assert not connect.called
    assert key.call_count == (0 if value is None else 1)


@pytest.mark.parametrize("usage", [[], {"total_tokens": True}, {"total_tokens": -1},
                                   {"total_tokens": "17"}, {"total_tokens": 1.5}])
def test_malformed_usage_cannot_be_recorded(bridge, usage):
    respond, *_ = bridge
    respond({"status": "completed", "output": [CALL], "usage": usage})
    with pytest.raises(provider.ProviderError):
        provider.select_tool(QUESTION, **OPTIONS, timeout=1)


@pytest.mark.parametrize("references, valid", [
    (["claim-b"], True),
    (["invented"], False),
    ("claim-a", False),
])
def test_comparison_checks_each_reference_against_the_supplied_schema(bridge, references, valid):
    respond, *_ = bridge
    parameters = {
        "type": "object",
        "properties": {
            "references": {"type": "array", "items": COMPARISON["properties"]["claim"]},
            "disputed": {"type": "boolean"},
            "reason": {"type": "string"},
        },
        "required": ["references", "disputed", "reason"],
        "additionalProperties": False,
    }
    arguments = {"references": references, "disputed": True, "reason": "Different assumptions"}
    respond({"status": "completed", "output": [
        CALL | {"name": "challenge", "arguments": json.dumps(arguments)},
    ]})
    options = dict(OPTIONS, question=QUESTION, name="challenge", parameters=parameters, timeout=1)
    if valid:
        assert provider.call_tool(**options)["arguments"] == arguments
    else:
        with pytest.raises(provider.MalformedToolOutput):
            provider.call_tool(**options)


@pytest.mark.parametrize("timeout", [0, -1, float("nan"), float("inf")])
def test_exhausted_or_invalid_timeout_never_starts_a_request(bridge, timeout):
    respond, _, connect, key = bridge
    respond({"status": "completed", "output": [CALL]})
    with pytest.raises(provider.ProviderError):
        provider.select_tool(QUESTION, **OPTIONS, timeout=timeout)
    assert not key.called and not connect.called


def test_slow_continuous_response_is_cancelled_at_the_total_deadline(bridge):
    _, _, connect, _ = bridge
    client, peer = socket.socketpair()
    connect.return_value = client
    closed = Event()

    def trickle():
        with peer:
            peer.settimeout(2)
            peer.recv(8192)
            try:
                peer.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 60\r\n\r\n")
                for _ in range(60):
                    peer.sendall(b" ")
                    closed.wait(0.02)
            except OSError:
                closed.set()

    thread = Thread(target=trickle, daemon=True)
    thread.start()
    start = monotonic()
    with pytest.raises(provider.ProviderTimeout, match="timed out"):
        provider.select_tool(QUESTION, **OPTIONS, timeout=0.2)
    assert monotonic() - start < 0.95
    assert closed.wait(0.5)


def test_comparison_cannot_silently_ignore_a_reference_constraint(bridge):
    respond, *_ = bridge
    parameters = COMPARISON | {"properties": {"claim": {"type": "string", "const": "claim-a"}}}
    respond({"status": "completed", "output": [
        CALL | {"name": "challenge", "arguments": '{"claim":"invented"}'},
    ]})
    with pytest.raises(provider.ProviderError):
        provider.call_tool(**OPTIONS, question=QUESTION, name="challenge", parameters=parameters, timeout=1)
