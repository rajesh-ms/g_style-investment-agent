"""Exercise the same loopback host policy as a local deployment."""

from functools import partial

from fastapi.testclient import TestClient as FastAPIClient


TestClient = partial(FastAPIClient, base_url="http://127.0.0.1:8000")
