from uuid import uuid4

import pytest
from pydantic import ValidationError

from src.schemas.jobs import RunCreate, SubmissionCreate

ROSTER = {
    "minimum_observers": 1,
    "roster": [
        {"post": "东岸望台", "observer": "方群"},
        {"post": "潮沟转接", "observer": "陈箐"},
    ],
}


def test_run_create_requires_exactly_one_source():
    with pytest.raises(ValidationError):
        RunCreate()
    with pytest.raises(ValidationError):
        RunCreate(input_id=uuid4(), relay="WH-芦洲东台")
    assert RunCreate(relay="WH-芦洲东台").relay == "WH-芦洲东台"
    assert RunCreate(input_id=uuid4()).relay is None


def test_submission_create_normalizes_content_by_channel():
    body = SubmissionCreate(
        submission_id=" R-1 ", relay="WH-芦洲东台", version=1, channel="roster",
        content={"minimum_observers": 1, "roster": [{"post": "东岸望台", "observer": "方群"},
                                                    {"post": "潮沟转接", "observer": "陈箐"}]},
    )
    assert body.submission_id == "R-1"
    assert body.content["roster"][0]["active"] is True  # 默认值补全，校验和稳定


def test_submission_create_rejects_bad_channel_and_bad_content():
    with pytest.raises(ValidationError):
        SubmissionCreate(submission_id="R-1", relay="WH-芦洲东台", version=1,
                         channel="telegram", content={})
    with pytest.raises(ValidationError):
        SubmissionCreate(submission_id="R-1", relay="WH-芦洲东台", version=0,
                         channel="roster", content=ROSTER)
    with pytest.raises(ValidationError):
        SubmissionCreate(submission_id="R-1", relay="WH-芦洲东台", version=1,
                         channel="withdrawals", content=ROSTER)
