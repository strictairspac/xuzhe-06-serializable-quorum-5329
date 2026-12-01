import functools

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from src.main import app
from src.models import metadata
from src.repositories import submissions as submissions_repo
from src.security.tokens import issue

ROSTER = {
    "minimum_observers": 1,
    "roster": [
        {"post": "东岸望台", "observer": "方群"},
        {"post": "潮沟转接", "observer": "陈箐"},
        {"post": "堤口备用", "observer": "陶松", "active": False},
    ],
}
WITHDRAWALS = {"withdrawal_posts": ["东岸望台", "潮沟转接"]}
RELAY = "WH-芦洲东台"


@pytest.fixture()
def client(monkeypatch):
    db = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
    )
    metadata.create_all(db)
    monkeypatch.setattr(
        "src.security.access.get_user",
        lambda email: {"email": email, "role": "operator"} if email else None,
    )
    monkeypatch.setattr(
        "src.routes.submissions.receive",
        functools.partial(submissions_repo.receive, db=db),
    )
    monkeypatch.setattr(
        "src.routes.submissions.read_submission",
        functools.partial(submissions_repo.read_submission, db=db),
    )
    monkeypatch.setattr(
        "src.routes.schedules.current_schedule",
        functools.partial(submissions_repo.current_schedule, db=db),
    )
    monkeypatch.setattr(
        "src.routes.schedules.read_schedule",
        functools.partial(submissions_repo.read_schedule, db=db),
    )
    monkeypatch.setattr(
        "src.routes.schedules.list_schedules",
        functools.partial(submissions_repo.list_schedules, db=db),
    )
    monkeypatch.setattr(
        "src.routes.runs.current_schedule",
        functools.partial(submissions_repo.current_schedule, db=db),
    )
    queued = []
    monkeypatch.setattr(
        "src.routes.runs.enqueue",
        lambda input_id, actor, schedule_id=None: queued.append(
            {"input_id": input_id, "actor": actor, "schedule_id": schedule_id}
        ) or {"id": "run-1", "input_id": input_id, "schedule_id": schedule_id, "status": "queued"},
    )
    test_client = TestClient(app)
    test_client.headers["Authorization"] = f"Bearer {issue('operator@demo.local')}"
    test_client.queued = queued
    yield test_client
    db.dispose()


def post_submission(client, submission_id, version, channel, content):
    return client.post("/api/submissions", json={
        "submission_id": submission_id, "relay": RELAY, "version": version,
        "channel": channel, "content": content,
    })


def test_full_intake_flow(client):
    reply = post_submission(client, "R-1", 1, "roster", ROSTER)
    assert reply.status_code == 201
    assert reply.json()["schedule"] is None

    reply = post_submission(client, "D-1", 1, "withdrawals", WITHDRAWALS)
    assert reply.status_code == 201
    schedule = reply.json()["schedule"]
    assert schedule["roster_submission"] == "R-1"
    assert schedule["withdrawal_submission"] == "D-1"

    reply = client.get(f"/api/relays/{RELAY}/schedules/current")
    assert reply.status_code == 200
    current = reply.json()
    assert current["roster_submission_id"] == "R-1"
    assert current["withdrawal_submission_id"] == "D-1"
    assert current["payload"]["relay"] == RELAY

    reply = client.get(f"/api/relays/{RELAY}/schedules")
    assert [item["version"] for item in reply.json()["items"]] == [1]
    reply = client.get(f"/api/relays/{RELAY}/schedules/1")
    assert reply.json()["id"] == current["id"]
    reply = client.get("/api/submissions/R-1")
    assert reply.json()["channel"] == "roster"


def test_replay_returns_200_and_conflict_returns_409(client):
    assert post_submission(client, "R-1", 1, "roster", ROSTER).status_code == 201
    replay = post_submission(client, "R-1", 1, "roster", ROSTER)
    assert replay.status_code == 200
    assert replay.json()["replayed"] is True

    changed = {**ROSTER, "minimum_observers": 2}
    conflict = post_submission(client, "R-1", 1, "roster", changed)
    assert conflict.status_code == 409
    conflict = post_submission(client, "R-2", 1, "roster", changed)
    assert conflict.status_code == 409


def test_invalid_combination_returns_422(client):
    assert post_submission(client, "R-1", 1, "roster", ROSTER).status_code == 201
    bad = {"withdrawal_posts": ["东岸望台", "堤口备用"]}
    assert post_submission(client, "D-1", 1, "withdrawals", bad).status_code == 422


def test_run_acceptance_pins_current_schedule(client):
    assert client.post("/api/runs", json={"relay": RELAY}).status_code == 409

    post_submission(client, "R-1", 1, "roster", ROSTER)
    post_submission(client, "D-1", 1, "withdrawals", WITHDRAWALS)
    reply = client.post("/api/runs", json={"relay": RELAY})
    assert reply.status_code == 202
    pinned = reply.json()["schedule_id"]
    assert client.queued[0]["schedule_id"] == pinned

    # 新版缺一份时，受理的演练仍定格最新的完整班表
    post_submission(client, "R-2", 2, "roster", ROSTER)
    reply = client.post("/api/runs", json={"relay": RELAY})
    assert reply.json()["schedule_id"] == pinned

    # 新版合成后再受理，定格新版班表
    post_submission(client, "D-2", 2, "withdrawals", WITHDRAWALS)
    reply = client.post("/api/runs", json={"relay": RELAY})
    assert reply.json()["schedule_id"] != pinned


def test_authentication_required(client):
    client.headers.pop("Authorization")
    assert client.get(f"/api/relays/{RELAY}/schedules/current").status_code == 401
    assert post_submission(client, "R-1", 1, "roster", ROSTER).status_code == 401
