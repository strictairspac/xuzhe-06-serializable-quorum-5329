import pytest
from pydantic import ValidationError

from src.domain.intake import (
    RosterReport, WithdrawalReport, combine, parse_content,
)

ROSTER = {
    "minimum_observers": 1,
    "roster": [
        {"post": "东岸望台", "observer": "方群"},
        {"post": "潮沟转接", "observer": "陈箐"},
        {"post": "堤口备用", "observer": "陶松", "active": False},
    ],
}
WITHDRAWALS = {"withdrawal_posts": ["东岸望台", "潮沟转接"]}


def test_roster_report_accepts_coherent_roster():
    report = RosterReport.model_validate(ROSTER)
    assert report.minimum_observers == 1
    assert [assignment.post for assignment in report.roster] == ["东岸望台", "潮沟转接", "堤口备用"]


def test_roster_report_rejects_duplicate_post():
    bad = {"minimum_observers": 1, "roster": [
        {"post": "东岸望台", "observer": "方群"},
        {"post": "东岸望台", "observer": "陈箐"},
    ]}
    with pytest.raises(ValidationError):
        RosterReport.model_validate(bad)


def test_roster_report_rejects_reused_observer():
    bad = {"minimum_observers": 1, "roster": [
        {"post": "东岸望台", "observer": "方群"},
        {"post": "潮沟转接", "observer": "方群"},
    ]}
    with pytest.raises(ValidationError):
        RosterReport.model_validate(bad)


def test_roster_report_rejects_roster_below_floor():
    bad = {"minimum_observers": 2, "roster": [
        {"post": "东岸望台", "observer": "方群"},
        {"post": "潮沟转接", "observer": "陈箐", "active": False},
    ]}
    with pytest.raises(ValidationError):
        RosterReport.model_validate(bad)


def test_withdrawal_report_requires_two_distinct_posts():
    assert WithdrawalReport.model_validate(WITHDRAWALS).withdrawal_posts == ["东岸望台", "潮沟转接"]
    with pytest.raises(ValidationError):
        WithdrawalReport.model_validate({"withdrawal_posts": ["东岸望台", "东岸望台"]})
    with pytest.raises(ValidationError):
        WithdrawalReport.model_validate({"withdrawal_posts": ["东岸望台"]})


def test_combine_merges_both_channels_into_payload():
    payload = combine("WH-芦洲东台", ROSTER, WITHDRAWALS)
    assert payload.relay == "WH-芦洲东台"
    assert payload.minimum_observers == 1
    assert payload.withdrawal_posts == ["东岸望台", "潮沟转接"]
    assert len(payload.roster) == 3


def test_combine_rejects_withdrawal_of_inactive_post():
    with pytest.raises(ValidationError):
        combine("WH-芦洲东台", ROSTER, {"withdrawal_posts": ["东岸望台", "堤口备用"]})


def test_combine_rejects_unknown_post():
    with pytest.raises(ValidationError):
        combine("WH-芦洲东台", ROSTER, {"withdrawal_posts": ["东岸望台", "西岸望台"]})


def test_parse_content_dispatches_by_channel():
    assert isinstance(parse_content("roster", ROSTER), RosterReport)
    assert isinstance(parse_content("withdrawals", WITHDRAWALS), WithdrawalReport)
    with pytest.raises(ValueError):
        parse_content("telegram", {})
