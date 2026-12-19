import json

from fastapi.testclient import TestClient

from research.api import create_app


def test_cli_demo_reopens_through_read_only_desk_without_fitting(tmp_path, capsys, monkeypatch):
    from research.monthly import ranking
    from research.monthly.__main__ import main

    db = tmp_path / "demo.db"
    args = ["--db", str(db)]
    assert main([*args, "demo"]) == 0
    output = json.loads(capsys.readouterr().out)
    identity = output["id"]
    assert output["url"] == f"/?tool=monthly&record={identity}"
    client = TestClient(create_app(db, tmp_path / "missing"))
    base = "/desk/monthly"
    records = client.get(base).json()["records"]
    assert [r["action"] for r in records] == ["evaluate", "develop"]
    assert records[0]["id"] == identity
    monkeypatch.setattr(ranking, "rank", lambda *_args, **_kwargs: 1 / 0)
    assert main([*args, "read", identity]) == 0
    saved = json.loads(capsys.readouterr().out)
    assert client.get(f"{base}/{identity}").json() == saved
    assert saved["mode"] == "fictional"
    assert saved["result"]["months"][0]["targets"]["equal_weight"]
    assert client.post(base, json={"action": "evaluate"}).status_code == 405
    assert client.get(base + "/bad-id").status_code == 422
    assert client.get(base + "/00000000-0000-0000-0000-000000000000").status_code == 404


def test_cli_rejects_broken_import_without_printing_private_path(tmp_path, capsys):
    from research.monthly.__main__ import main

    assert main(["--db", str(tmp_path / "demo.db"), "import", str(tmp_path / "private.json")]) == 1
    assert "private.json" not in capsys.readouterr().err


def test_monthly_interrupt_only_recovers_stopped_monthly_work(tmp_path, capsys):
    from research.journal import Journal
    from research.monthly import Desk
    from research.monthly.__main__ import main

    path = tmp_path / "recovery.db"
    desk = Desk(Journal(path))
    args = ["--db", str(path), "interrupt"]
    desk.ledger.begin("quarterly", dict(action="review"))
    with desk.ledger.writer("monthly"):
        desk.ledger.begin("monthly", dict(action="monthly:settle", mode="simulated"))
        assert main([*args, "monthly"]) == 1
        assert desk.read("monthly")["status"] == "running"
    assert main([*args, "quarterly"]) == 1
    assert desk.ledger.read("quarterly")["status"] == "running"
    assert main([*args, "monthly"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "interrupted"
    assert desk.history()[0]["status"] == "interrupted"
