"""What a drift tool reported, in one shape for every tool (system design, section 5)."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    FiniteFloat,
    model_validator,
)

# Rejects times without an offset, and stores the rest as UTC.
UtcDatetime = Annotated[AwareDatetime, AfterValidator(lambda t: t.astimezone(UTC))]

Outcome = Literal["drifted", "ok", "warning", "missing", "unknown"]


class Tool(StrEnum):
    EVIDENTLY = "evidently"
    CUSTOM = "custom"


class DataWindow(BaseModel):
    """A period of data: start is included, end is not."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    start: UtcDatetime
    end: UtcDatetime
    rows: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.end <= self.start:
            raise ValueError("end must be after start")
        return self


class FeatureDrift(BaseModel):
    model_config = ConfigDict(frozen=True)

    feature: str
    outcome: Outcome
    method: str | None = None
    score: FiniteFloat | None = None  # for display; not comparable across methods
    threshold: FiniteFloat | None = None


class DriftRun(BaseModel):
    model_config = ConfigDict(frozen=True)

    run_id: str
    system: str
    tool: Tool
    finished_at: datetime
    current: DataWindow
    reference: DataWindow
    features: list[FeatureDrift]
    report_url: str | None = None
