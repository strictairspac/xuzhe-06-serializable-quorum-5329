import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.pool import StaticPool

from src.domain.intake import InvalidCombination, SubmissionConflict
from src.models import metadata, schedules, submissions
from src.repositories.submissions import current_schedule, list_schedules, read_schedule, receive
from src.schemas.jobs import SubmissionCreate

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
ACTOR = "operator@demo.local"


@pytest.fixture()
def db():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
    )
    metadata.create_all(engine)
    yield engine
    engine.dispose()


def send(db, submission_id, relay, version, channel, content):
    body = SubmissionCreate(
        submission_id=submission_id, relay=relay, version=version,
        channel=channel, content=content,
    )
    return receive(
        submission_id=body.submission_id, relay=body.relay, version=body.version,
        channel=body.channel, content=body.content, actor=ACTOR, db=db,
    )


def count(db, table):
    with db.connect() as connection:
        return connection.scalar(select(func.count()).select_from(table))


def test_pair_synthesizes_schedule_with_both_submission_ids(db):
    _, _, schedule = send(db, "R-1", RELAY, 1, "roster", ROSTER)
    assert schedule is None
    _, _, schedule = send(db, "D-1", RELAY, 1, "withdrawals", WITHDRAWALS)
    assert schedule is not None
    assert schedule["roster_submission"] == "R-1"
    assert schedule["withdrawal_submission"] == "D-1"

    current = current_schedule(RELAY, db=db)
    assert current["version"] == 1
    assert current["roster_submission_id"] == "R-1"
    assert current["withdrawal_submission_id"] == "D-1"
    assert current["payload"]["relay"] == RELAY
    assert current["payload"]["withdrawal_posts"] == WITHDRAWALS["withdrawal_posts"]


def test_replay_same_submission_adds_no_schedule(db):
    send(db, "R-1", RELAY, 1, "roster", ROSTER)
    send(db, "D-1", RELAY, 1, "withdrawals", WITHDRAWALS)
    assert count(db, schedules) == 1

    submission, replayed, schedule = send(db, "D-1", RELAY, 1, "withdrawals", WITHDRAWALS)
    assert replayed is True
    assert submission["id"] == "D-1"
    assert schedule["id"] is not None  # 重试仍能读到已合成的班表
    assert count(db, submissions) == 2
    assert count(db, schedules) == 1


def test_same_id_with_different_content_is_rejected(db):
    send(db, "R-1", RELAY, 1, "roster", ROSTER)
    changed = {**ROSTER, "minimum_observers": 2}
    with pytest.raises(SubmissionConflict):
        send(db, "R-1", RELAY, 1, "roster", changed)
    assert count(db, submissions) == 1


def test_same_version_same_channel_conflict_is_rejected(db):
    send(db, "R-1", RELAY, 1, "roster", ROSTER)
    changed = {
        "minimum_observers": 1,
        "roster": [
            {"post": "东岸望台", "observer": "方群"},
            {"post": "潮沟转接", "observer": "陈箐"},
        ],
    }
    with pytest.raises(SubmissionConflict):
        send(db, "R-2", RELAY, 1, "roster", changed)
    assert count(db, submissions) == 1


def test_same_content_with_new_id_is_idempotent_replay(db):
    send(db, "R-1", RELAY, 1, "roster", ROSTER)
    submission, replayed, schedule = send(db, "R-9", RELAY, 1, "roster", ROSTER)
    assert replayed is True
    assert submission["id"] == "R-1"  # 返回已入库的来件，不新增记录
    assert schedule is None
    assert count(db, submissions) == 1


def test_invalid_combination_rolls_back_completing_submission(db):
    send(db, "R-1", RELAY, 1, "roster", ROSTER)
    with pytest.raises(InvalidCombination):
        send(db, "D-1", RELAY, 1, "withdrawals", {"withdrawal_posts": ["东岸望台", "堤口备用"]})
    assert count(db, submissions) == 1  # 合成失败时第二份来件不入库
    assert count(db, schedules) == 0

    _, _, schedule = send(db, "D-2", RELAY, 1, "withdrawals", WITHDRAWALS)
    assert schedule is not None
    assert schedule["withdrawal_submission"] == "D-2"


def test_current_schedule_never_regresses(db):
    send(db, "R-2", RELAY, 2, "roster", ROSTER)
    send(db, "D-2", RELAY, 2, "withdrawals", WITHDRAWALS)
    assert current_schedule(RELAY, db=db)["version"] == 2

    # 旧版乱序补齐：现用班表保持第 2 版
    send(db, "R-1", RELAY, 1, "roster", ROSTER)
    send(db, "D-1", RELAY, 1, "withdrawals", WITHDRAWALS)
    assert current_schedule(RELAY, db=db)["version"] == 2

    # 新版缺一份：仍用最新的完整班表
    send(db, "R-3", RELAY, 3, "roster", ROSTER)
    current = current_schedule(RELAY, db=db)
    assert current["version"] == 2
    assert current["roster_submission_id"] == "R-2"

    # 新版补齐后切换到第 3 版
    send(db, "D-3", RELAY, 3, "withdrawals", WITHDRAWALS)
    assert current_schedule(RELAY, db=db)["version"] == 3


def test_schedule_readback_and_listing(db):
    send(db, "R-1", RELAY, 1, "roster", ROSTER)
    send(db, "D-1", RELAY, 1, "withdrawals", WITHDRAWALS)
    send(db, "R-2", RELAY, 2, "roster", ROSTER)
    send(db, "D-2", RELAY, 2, "withdrawals", WITHDRAWALS)

    versions = [item["version"] for item in list_schedules(RELAY, 20, 0, db=db)]
    assert versions == [2, 1]
    first = read_schedule(RELAY, 1, db=db)
    assert first["roster_submission_id"] == "R-1"
    assert first["withdrawal_submission_id"] == "D-1"
    assert read_schedule(RELAY, 9, db=db) is None
    assert current_schedule("WH-不存在", db=db) is None
