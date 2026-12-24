import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from polyidus.config import Config
from polyidus.core.drift import DriftRun
from polyidus.triggers.api import MAX_BODY_BYTES, create_app

FIXTURES = Path(__file__).parents[2] / "fixtures" / "evidently" / "0.7.23"
AUTH = {"Authorization": "Bearer churn-token"}
URL = "/v1/drift-runs"


class FakeHandler:
    def __init__(self):
        self.runs: list[DriftRun] = []

    def handle(self, run: DriftRun) -> None:
        self.runs.append(run)


def config(**submitter) -> Config:
    job = {"token": "env:CHURN_TOKEN", "systems": ["churn"], **submitter}
    return Config.model_validate(
        {"submitters": {"job": job}, "systems": {"churn": {}, "fraud": {}}}
    )


@pytest.fixture(autouse=True)
def token(monkeypatch):
    monkeypatch.setenv("CHURN_TOKEN", "churn-token")


@pytest.fixture
def handler() -> FakeHandler:
    return FakeHandler()


@pytest.fixture
def client(handler) -> TestClient:
    return TestClient(create_app(config(), handler))


def body(**overrides) -> dict:
    return {
        "schema_version": "1",
        "run_id": "r1",
        "system": "churn",
        "tool": "custom",
        "finished_at": "2027-01-12T07:34:00+05:30",
        "current": {"start": "2027-01-05T00:00:00Z", "end": "2027-01-12T00:00:00Z", "rows": 5},
        "reference": {"start": "2026-12-08T00:00:00Z", "end": "2027-01-05T00:00:00Z"},
        "result": {"features": [{"feature": "minutes_watched", "drifted": True}]},
        **overrides,
    }


def test_custom_run(client, handler):
    r = client.post(URL, json=body(), headers=AUTH)
    assert r.status_code == 202
    assert r.json()["run_id"] == "r1"
    assert r.json()["features"][0]["outcome"] == "drifted"
    [run] = handler.runs
    assert run.system == "churn"
    assert run.finished_at == datetime(2027, 1, 12, 2, 4, tzinfo=UTC)
    assert run.finished_at.tzinfo is UTC


def test_evidently_run(client):
    result = json.loads((FIXTURES / "distance.json").read_text(encoding="utf-8"))
    request = body(tool="evidently", tool_version="0.7.23", result=result)
    r = client.post(URL, json=request, headers=AUTH)
    assert r.status_code == 202
    outcomes = {f["feature"]: f["outcome"] for f in r.json()["features"]}
    assert outcomes == {"minutes_watched": "drifted", "sessions": "ok", "device": "ok"}


@pytest.mark.parametrize(
    "headers",
    [{}, {"Authorization": "Bearer wrong"}, {"Authorization": "Basic churn-token"}],
)
def test_401(client, handler, headers):
    # Also with an invalid body: a stranger learns nothing about the format.
    for request in (body(), {}):
        r = client.post(URL, json=request, headers=headers)
        assert r.status_code == 401
        assert r.headers["WWW-Authenticate"] == "Bearer"
    assert handler.runs == []


def test_403_does_not_reveal_which_systems_exist(client, handler):
    existing = client.post(URL, json=body(system="fraud"), headers=AUTH)
    unknown = client.post(URL, json=body(system="nope"), headers=AUTH)
    assert existing.status_code == unknown.status_code == 403
    assert existing.json() == unknown.json()
    assert handler.runs == []


@pytest.mark.parametrize("chunked", [False, True])
def test_413(client, handler, chunked):
    data = b"x" * (MAX_BODY_BYTES + 1)
    content = iter([data[:1000], data[1000:]]) if chunked else data
    assert client.post(URL, content=content, headers=AUTH).status_code == 413
    assert handler.runs == []


@pytest.mark.parametrize(
    ("overrides", "path"),
    [
        ({"tool": "nannyml"}, "tool"),
        ({"schema_version": "2"}, "schema_version"),
        ({"run_id": ""}, "run_id"),
        ({"finished_at": "2027-01-12T02:04:00"}, "finished_at"),  # no offset
        ({"current": {"start": "2027-01-05T00:00:00Z"}}, "current.end"),
        (
            {"current": {"start": "2027-01-05T00:00:00Z", "end": "2027-01-05T00:00:00Z"}},
            "current",
        ),
        ({"report_url": "not a url"}, "report_url"),
        ({"systm": "churn"}, "systm"),
        ({"result": []}, "result"),
        ({"result": {"features": []}}, "result.features"),
        ({"tool": "evidently", "result": {}}, "tool_version"),
    ],
)
def test_422_names_the_field(client, handler, overrides, path):
    r = client.post(URL, json=body(**overrides), headers=AUTH)
    assert r.status_code == 422
    assert [e["path"] for e in r.json()["errors"]] == [path]
    assert handler.runs == []


def test_422_for_malformed_json(client):
    r = client.post(URL, content=b"{", headers={**AUTH, "Content-Type": "application/json"})
    assert r.status_code == 422


def test_errors_do_not_echo_values(client):
    r = client.post(URL, json=body(tool="private-value"), headers=AUTH)
    assert "private-value" not in r.text


def test_config_rejects_a_literal_secret_without_repeating_it():
    with pytest.raises(ValueError) as e:
        config(token="s3cret-value")
    assert "s3cret-value" not in str(e.value)


def test_config_rejects_an_unset_secret(monkeypatch):
    monkeypatch.delenv("CHURN_TOKEN")
    with pytest.raises(ValueError, match="missing or empty"):
        config()


def test_config_rejects_an_unknown_system():
    with pytest.raises(ValueError, match="unknown systems"):
        config(systems=["chrun"])
