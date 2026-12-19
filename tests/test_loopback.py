import pytest
from fastapi.testclient import TestClient

from research.api import create_app


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path / "desk.db", tmp_path / "unused"),
                      base_url="http://127.0.0.1:8000")


@pytest.mark.parametrize("host", ["127.0.0.1:8000", "localhost", "[::1]:8000"])
def test_local_api_accepts_loopback_hosts(client, host):
    assert client.get("/filing-sets", headers={"Host": host}).status_code == 200


@pytest.mark.parametrize("host", ["example.invalid", "localhost.example.invalid:8000", "127.0.0.1:invalid"])
def test_api_rejects_nonloopback_or_malformed_host_before_reading_data(client, host):
    assert client.get("/filing-sets", headers={"Host": host}).status_code == 400


@pytest.mark.parametrize("origin", ["null", "https://example.invalid", "http://127.0.0.1:9000"])
def test_api_blocks_foreign_write_origin_before_dispatch(client, origin):
    assert client.post("/runs", json={}, headers={"Origin": origin}).status_code == 403


def test_api_permits_local_writes_and_non_browser_clients(client):
    for headers in ({}, {"Origin": "http://127.0.0.1:8000"}):
        assert client.post("/runs", json={}, headers=headers).status_code == 422
    assert client.post("/runs", json={}, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
