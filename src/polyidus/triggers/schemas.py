"""Request and response bodies of the drift-run endpoint (LLD section 10.2)."""

from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, HttpUrl

from polyidus.core.drift import DataWindow, DriftRun, FeatureDrift, Tool, UtcDatetime


class DriftRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")  # a misspelled field is an error

    schema_version: Literal["1"]
    run_id: str = Field(min_length=1, max_length=200)
    system: str = Field(min_length=1)
    tool: Tool
    tool_version: str | None = None
    finished_at: UtcDatetime
    current: DataWindow
    reference: DataWindow
    report_url: HttpUrl | None = None
    result: dict[str, Any]  # its shape depends on the tool; the parser checks it


class DriftRunResponse(BaseModel):
    run_id: str
    features: list[FeatureDrift]

    @classmethod
    def of(cls, run: DriftRun) -> Self:
        return cls(run_id=run.run_id, features=run.features)


class ErrorDetail(BaseModel):
    path: str | None = None
    message: str


class ErrorResponse(BaseModel):
    errors: list[ErrorDetail]
