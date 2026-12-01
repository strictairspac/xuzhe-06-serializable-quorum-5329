from hashlib import sha256
from uuid import NAMESPACE_URL, uuid5

from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from src.config import PROJECT
from src.constants import Action
from src.database import engine
from src.domain.intake import (
    CHANNELS, ROSTER, WITHDRAWALS, InvalidCombination, SubmissionConflict, combine,
)
from src.encoding import checksum, now_ms
from src.models import inputs, schedules, submissions
from src.repositories.audit import record


def _lock_key(relay: str, version: int) -> int:
    digest = sha256(f"{PROJECT}\n{relay}\n{version}".encode()).digest()
    return int.from_bytes(digest[:8], byteorder="big", signed=True)


def _lock_pair(connection, relay: str, version: int) -> None:
    # 同一接力点同一版的两路来件可能并发入库。按（接力点, 版）加事务级咨询锁，
    # 让第二份来件等到第一份提交后再检查齐套，避免两份来件互相错过、永远合不成班表。
    if connection.dialect.name == "postgresql":
        connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _lock_key(relay, version)})


def _find_submission(connection, submission_id: str):
    return connection.execute(
        select(submissions).where(submissions.c.id == submission_id)
    ).mappings().first()


def _find_natural(connection, relay: str, version: int, channel: str):
    return connection.execute(
        select(submissions).where(
            submissions.c.relay == relay,
            submissions.c.version == version,
            submissions.c.channel == channel,
        )
    ).mappings().first()


def _schedule_row(connection, relay: str, version: int):
    row = connection.execute(
        select(schedules).where(schedules.c.relay == relay, schedules.c.version == version)
    ).mappings().first()
    return dict(row) if row else None


def _same_submission(stored, incoming: dict) -> bool:
    return all(stored[key] == incoming[key] for key in ("relay", "version", "channel", "checksum"))


def synthesize(connection, relay: str, version: int, actor: str):
    parts = {
        row["channel"]: row
        for row in connection.execute(
            select(submissions).where(submissions.c.relay == relay, submissions.c.version == version)
        ).mappings()
    }
    if set(parts) != set(CHANNELS):
        return None
    try:
        payload = combine(relay, parts[ROSTER]["content"], parts[WITHDRAWALS]["content"])
    except ValidationError as error:
        raise InvalidCombination("两份来件无法合成有效班表，请核对在岗岗位与撤班岗位") from error
    existing = _schedule_row(connection, relay, version)
    if existing is not None:
        return existing
    data = payload.model_dump(mode="json")
    digest = checksum(data)
    input_id = str(uuid5(NAMESPACE_URL, f"{PROJECT}/schedule-input/{relay}/{version}"))
    connection.execute(inputs.insert().values(
        id=input_id, label=f"{relay} 第{version}版班表", owner=actor,
        checksum=digest, payload=data, is_demo=False, created_at_ms=now_ms(),
    ))
    row = {
        "id": str(uuid5(NAMESPACE_URL, f"{PROJECT}/schedule/{relay}/{version}")),
        "relay": relay, "version": version,
        "roster_submission": parts[ROSTER]["id"],
        "withdrawal_submission": parts[WITHDRAWALS]["id"],
        "input_id": input_id, "checksum": digest, "created_at_ms": now_ms(),
    }
    connection.execute(schedules.insert().values(**row))
    record(connection, actor, Action.SYNTHESIZED, row["id"])
    return row


def receive(*, submission_id: str, relay: str, version: int, channel: str, content: dict,
            actor: str, db=engine):
    incoming = {"relay": relay, "version": version, "channel": channel, "checksum": checksum(content)}
    with db.begin() as connection:
        _lock_pair(connection, relay, version)
        by_id = _find_submission(connection, submission_id)
        if by_id is not None:
            if not _same_submission(by_id, incoming):
                raise SubmissionConflict("来件编号已被不同的来件占用")
            return dict(by_id), True, _schedule_row(connection, relay, version)
        by_natural = _find_natural(connection, relay, version, channel)
        if by_natural is not None:
            if by_natural["checksum"] != incoming["checksum"]:
                raise SubmissionConflict("同版同来源的来件内容冲突，拒收")
            return dict(by_natural), True, _schedule_row(connection, relay, version)
        row = {
            "id": submission_id, "relay": relay, "version": version, "channel": channel,
            "content": content, "checksum": incoming["checksum"],
            "received_by": actor, "created_at_ms": now_ms(),
        }
        try:
            connection.execute(submissions.insert().values(**row))
        except IntegrityError as error:
            raise SubmissionConflict("来件编号或同版同来源的来件冲突") from error
        record(connection, actor, Action.NEW_SUBMISSION, submission_id)
        schedule = synthesize(connection, relay, version, actor)
        return row, False, schedule


def _summary(row) -> dict:
    return {
        "id": row["id"], "relay": row["relay"], "version": row["version"],
        "roster_submission_id": row["roster_submission"],
        "withdrawal_submission_id": row["withdrawal_submission"],
        "input_id": row["input_id"], "checksum": row["checksum"],
        "created_at_ms": row["created_at_ms"],
    }


def _payload_of(connection, input_id: str):
    return connection.execute(select(inputs.c.payload).where(inputs.c.id == input_id)).scalar_one()


def read_submission(submission_id: str, db=engine):
    with db.connect() as connection:
        row = _find_submission(connection, submission_id)
        return dict(row) if row else None


def current_schedule(relay: str, db=engine):
    # 现用班表按版本号取最新合成版，旧版乱序补齐只会追加历史，现用班表不会倒退。
    query = select(schedules).where(schedules.c.relay == relay).order_by(schedules.c.version.desc())
    with db.connect() as connection:
        row = connection.execute(query.limit(1)).mappings().first()
        if row is None:
            return None
        return {**_summary(row), "payload": _payload_of(connection, row["input_id"])}


def read_schedule(relay: str, version: int, db=engine):
    with db.connect() as connection:
        row = _schedule_row(connection, relay, version)
        if row is None:
            return None
        return {**_summary(row), "payload": _payload_of(connection, row["input_id"])}


def list_schedules(relay: str, limit: int, offset: int, db=engine):
    query = (
        select(schedules).where(schedules.c.relay == relay)
        .order_by(schedules.c.version.desc()).limit(limit).offset(offset)
    )
    with db.connect() as connection:
        return [_summary(row) for row in connection.execute(query).mappings()]


def schedule_for_input(input_id: str, db=engine):
    with db.connect() as connection:
        row = connection.execute(
            select(schedules).where(schedules.c.input_id == input_id)
        ).mappings().first()
        return dict(row) if row else None
