from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.domain.inputs import Assignment, Code, Payload

ROSTER = "roster"  # 接力点来件：在岗人员与人数底线
WITHDRAWALS = "withdrawals"  # 调度台来件：两份同步撤班申请
CHANNELS = (ROSTER, WITHDRAWALS)


class SubmissionConflict(Exception):
    """同一份来件编号被不同内容占用，或同版同来源的来件内容冲突。"""


class InvalidCombination(Exception):
    """同一接力点同一版的两份来件到齐，但无法合成有效班表。"""


class RosterReport(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    minimum_observers: int = Field(ge=1, le=12)
    roster: list[Assignment] = Field(min_length=2, max_length=24)

    @model_validator(mode="after")
    def coherent_roster(self):
        if len({assignment.post for assignment in self.roster}) != len(self.roster):
            raise ValueError("岗位编号必须唯一")
        if len({assignment.observer for assignment in self.roster}) != len(self.roster):
            raise ValueError("每名观测员在同一个接力点只能安排一个岗位")
        if sum(1 for assignment in self.roster if assignment.active) < self.minimum_observers:
            raise ValueError("起始班表低于最低在岗人数")
        return self


class WithdrawalReport(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    withdrawal_posts: list[Code] = Field(min_length=2, max_length=2)

    @model_validator(mode="after")
    def distinct_posts(self):
        if len(set(self.withdrawal_posts)) != 2:
            raise ValueError("两份撤班申请必须对应不同岗位")
        return self


def parse_content(channel: str, content: dict):
    if channel == ROSTER:
        return RosterReport.model_validate(content)
    if channel == WITHDRAWALS:
        return WithdrawalReport.model_validate(content)
    raise ValueError("未知来件通道")


def combine(relay: str, roster_content: dict, withdrawal_content: dict) -> Payload:
    roster = RosterReport.model_validate(roster_content)
    withdrawals = WithdrawalReport.model_validate(withdrawal_content)
    return Payload(
        relay=relay,
        minimum_observers=roster.minimum_observers,
        roster=roster.roster,
        withdrawal_posts=withdrawals.withdrawal_posts,
    )
