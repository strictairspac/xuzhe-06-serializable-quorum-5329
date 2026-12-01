import json
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import func, select

from src.config import DEMO_PASSWORD, PROJECT
from src.constants import Role
from src.database import engine
from src.domain.fixtures import SAMPLE
from src.domain.inputs import Payload
from src.domain.intake import ROSTER, WITHDRAWALS, RosterReport, WithdrawalReport
from src.encoding import checksum, now_ms
from src.models import inputs, schedules, submissions, users
from src.repositories.seed import insert_if_missing
from src.repositories.submissions import synthesize
from src.security.passwords import hash_password


def seed() -> dict:
    parsed = Payload.model_validate(SAMPLE).model_dump(mode="json")
    with engine.begin() as connection:
        for role in Role:
            email = f"{role}@demo.local"
            if connection.execute(select(users.c.email).where(users.c.email == email)).first() is None:
                insert_if_missing(connection, users, {
                    "email": email, "role": role, "password_hash": hash_password(DEMO_PASSWORD),
                }, "email")
        demo_id = str(uuid5(NAMESPACE_URL, f"{PROJECT}/demo"))
        insert_if_missing(connection, inputs, {
            "id": demo_id, "label": "交班样本", "owner": "admin@demo.local",
            "checksum": checksum(parsed), "payload": parsed, "is_demo": True, "created_at_ms": now_ms(),
        }, "id")
        relay = SAMPLE["relay"]
        demo_submissions = [
            (
                ROSTER,
                RosterReport.model_validate({
                    "minimum_observers": SAMPLE["minimum_observers"], "roster": SAMPLE["roster"],
                }).model_dump(mode="json"),
            ),
            (
                WITHDRAWALS,
                WithdrawalReport.model_validate({
                    "withdrawal_posts": SAMPLE["withdrawal_posts"],
                }).model_dump(mode="json"),
            ),
        ]
        for channel, content in demo_submissions:
            insert_if_missing(connection, submissions, {
                "id": str(uuid5(NAMESPACE_URL, f"{PROJECT}/demo/submission/{channel}")),
                "relay": relay, "version": 1, "channel": channel, "content": content,
                "checksum": checksum(content), "received_by": "admin@demo.local",
                "created_at_ms": now_ms(),
            }, "id")
        synthesize(connection, relay, 1, "admin@demo.local")
        return {
            "users": connection.scalar(select(func.count()).select_from(users)),
            "batches": connection.scalar(select(func.count()).select_from(inputs)),
            "submissions": connection.scalar(select(func.count()).select_from(submissions)),
            "schedules": connection.scalar(select(func.count()).select_from(schedules)),
            "sample_id": demo_id,
        }


if __name__ == "__main__":
    print(json.dumps(seed(), ensure_ascii=False))
