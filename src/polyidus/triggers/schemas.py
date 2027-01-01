"""Request and response bodies of the drift-run endpoint (system design, section 5)."""

from collections.abc import Mapping, Sequence
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, HttpUrl

from polyidus.core.drift import DataWindow, FeatureDrift, Tool, UtcDatetime
from polyidus.core.incident import Decision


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


class FeatureResult(FeatureDrift):
    incident_id: int | None = None


class DriftRunResponse(BaseModel):
    run_id: str
    revision: int
    decision: Decision
    features: list[FeatureResult]

    @classmethod
    def of(
        cls,
        run_id: str,
        revision: int,
        decision: Decision,
        features: Sequence[FeatureDrift],
        incidents: Mapping[str, int],
    ) -> Self:
        return cls(
            run_id=run_id,
            revision=revision,
            decision=decision,
            features=[
                FeatureResult(**f.model_dump(), incident_id=incidents.get(f.feature))
                for f in features
            ],
        )


class ErrorDetail(BaseModel):
    path: str | None = None
    message: str


class ErrorResponse(BaseModel):
    errors: list[ErrorDetail]
