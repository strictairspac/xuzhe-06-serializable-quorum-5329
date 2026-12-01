from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.domain.inputs import Code, Payload
from src.domain.intake import parse_content


class BatchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    label: str = Field(min_length=1, max_length=100)
    data: Payload


class SubmissionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    submission_id: str = Field(min_length=1, max_length=64)
    relay: Code
    version: int = Field(ge=1, le=2_147_483_647)
    channel: Literal["roster", "withdrawals"]
    content: dict

    @model_validator(mode="after")
    def normalize_content(self):
        self.content = parse_content(self.channel, self.content).model_dump(mode="json")
        return self


class RunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    input_id: UUID | None = None
    relay: Code | None = None

    @model_validator(mode="after")
    def exactly_one_source(self):
        if (self.input_id is None) == (self.relay is None):
            raise ValueError("input_id 与 relay 必须且只能提供一个")
        return self
