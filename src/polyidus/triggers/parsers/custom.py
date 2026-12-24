"""Parser for ``tool: "custom"``: the caller already sends our simple format."""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, StrictBool, ValidationError

from polyidus.core.drift import FeatureDrift

from .base import ParseError


class _Feature(BaseModel):
    model_config = ConfigDict(extra="forbid")

    feature: str = Field(min_length=1)
    drifted: StrictBool
    method: str | None = None
    score: FiniteFloat | None = None
    threshold: FiniteFloat | None = None


class _Result(BaseModel):
    model_config = ConfigDict(extra="forbid")

    features: list[_Feature] = Field(min_length=1)


class CustomParser:
    def parse(self, result: dict[str, Any], tool_version: str | None) -> list[FeatureDrift]:
        try:
            parsed = _Result.model_validate(result)
        except ValidationError as e:
            raise ParseError.from_validation(e, "result") from e

        seen: set[str] = set()
        for i, f in enumerate(parsed.features):
            if f.feature in seen:
                raise ParseError(f"result.features[{i}].feature", f"{f.feature!r} is repeated")
            seen.add(f.feature)

        return [
            FeatureDrift(
                feature=f.feature,
                outcome="drifted" if f.drifted else "ok",
                method=f.method,
                score=f.score,
                threshold=f.threshold,
            )
            for f in parsed.features
        ]
