"""Step 3: the fields that each kind of file may have, checked one file at a time."""

import re
from collections.abc import Iterator
from datetime import timedelta
from types import NoneType, UnionType
from typing import Annotated, Any, NoReturn, Self, Union, get_args, get_origin

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainValidator,
    ValidationError,
    model_validator,
)
from pydantic_core import ErrorDetails, PydanticCustomError

from .problems import Problem, did_you_mean
from .secrets import SecretRef
from .yaml_reader import DataPath, Document


def fail(message: str, hint: str | None = None, at: str | None = None) -> NoReturn:
    """Raises an error that ``explain`` shows as written. ``at`` names a field inside."""
    raise PydanticCustomError("polyidus", "invalid", {"message": message, "hint": hint, "at": at})


# --- Kinds of value ---


def _name(value: str) -> str:
    if re.fullmatch(r"[a-z][a-z0-9-]{0,62}", value):
        return value
    suggestion = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    if len(value) > 63:
        fail("A name can have at most 63 characters.")
    fail(
        f'"{value}" is not a valid name. Use lowercase letters, digits, and hyphens, '
        "starting with a letter.",
        f'Try "{suggestion}".' if re.fullmatch(r"[a-z][a-z0-9-]*", suggestion) else None,
    )


def _duration(value: Any) -> timedelta:
    match = re.fullmatch(r"([1-9][0-9]{0,4})([mhd])", value) if isinstance(value, str) else None
    if not match:
        fail("This is not a valid duration.", "Use a number and m, h, or d, such as 30d.")
    unit = {"m": "minutes", "h": "hours", "d": "days"}[match[2]]
    return timedelta(**{unit: int(match[1])})


def _column(value: str) -> str:
    dataset, dot, column = value.partition(".")
    if not (dataset and dot and column):
        fail(f'"{value}" does not name a column.', "Write it as dataset.column.")
    return value


def _secret(value: Any) -> SecretRef:
    hint = "Use env:NAME, or file: with a full path."
    if not isinstance(value, str):
        fail("A secret must be a reference, not the secret itself.", hint)
    try:
        return SecretRef(value)
    except ValueError as e:
        fail(str(e), hint)


def _covers(value: Any) -> Any:
    if isinstance(value, str):
        fail("Say which input this covers.", f"Write {{ input-name: {value} }}.")
    return value


def _allow_entry(value: Any) -> str | dict[str, str]:
    if isinstance(value, str) and value:
        return value
    if isinstance(value, dict) and value and all(isinstance(v, str) and v for v in value.values()):
        return value
    fail("An entry must be text, or labels such as { app: payments }.", "Add quotes if needed.")


def _version(value: Any) -> int:
    if type(value) is int and value == 1:
        return value
    fail("Only version 1 is supported.", "Write version: 1.")


Text = Annotated[str, Field(min_length=1)]
Name = Annotated[str, AfterValidator(_name)]
ColumnName = Annotated[str, AfterValidator(_column)]
Duration = Annotated[timedelta, PlainValidator(_duration)]
Secret = Annotated[SecretRef, PlainValidator(_secret)]
Description = Annotated[str, Field(min_length=1, max_length=500)]
AllowEntry = Annotated[Any, PlainValidator(_allow_entry)]


class StrictModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        frozen=True,
        arbitrary_types_allowed=True,
        hide_input_in_errors=True,
    )


# --- Pipeline files ---


class LocationModel(StrictModel):
    """Only partly checked here: the other fields depend on the tool, named in another file."""

    model_config = ConfigDict(extra="allow")

    connection: Name

    @property
    def fields(self) -> dict[str, Any]:
        return self.model_extra or {}


class DatasetModel(StrictModel):
    data: LocationModel | None = None
    changes: Annotated[list[LocationModel], Field(min_length=1)] | None = None
    external: bool = False
    owner: Text | None = None
    description: Description | None = None


class ProcessModel(StrictModel):
    reads: Annotated[list[Name], Field(min_length=1)] | None = None
    writes: Annotated[list[Name], Field(min_length=1)] | None = None
    covers: Annotated[dict[str, Duration], BeforeValidator(_covers)] = {}
    derives: dict[ColumnName, Annotated[list[ColumnName], Field(min_length=1)]] = {}
    runs: Annotated[list[LocationModel], Field(min_length=1)] | None = None
    changes: Annotated[list[LocationModel], Field(min_length=1)] | None = None
    logs: Annotated[list[LocationModel], Field(min_length=1)] | None = None
    owner: Text | None = None
    description: Description | None = None

    @model_validator(mode="after")
    def _connected(self) -> Self:
        if not (self.reads or self.writes):
            fail('A process needs "reads", "writes", or both.')
        return self


class FileModel(StrictModel):
    version: Annotated[int, PlainValidator(_version)]


class PipelineFile(FileModel):
    datasets: dict[Name, DatasetModel] = {}
    processes: dict[Name, ProcessModel] = {}


# --- System files ---


class FeatureGroupModel(StrictModel):
    from_: Name = Field(alias="from")
    columns: Annotated[list[Text], Field(min_length=1)]
    rename: dict[Text, Text] = {}


class SystemModel(StrictModel):
    features: Annotated[list[FeatureGroupModel], Field(min_length=1)]
    notify: Annotated[list[LocationModel], Field(min_length=1)] | None = None


class SystemFile(FileModel):
    systems: dict[Name, SystemModel]


# --- The connections file ---

AUTH_FIELDS = {
    "password": {"user", "secret"},
    "token": {"secret"},
    "workload_identity": set(),
    "github_app": {"app_id", "secret"},
}
ADDRESS_FIELDS = ("host", "url", "database", "bucket", "sender")


class Auth(StrictModel):
    method: str
    user: Text | None = None
    secret: Secret | None = None
    app_id: int | None = None

    @model_validator(mode="after")
    def _fits_method(self) -> Self:
        if self.method not in AUTH_FIELDS:
            fail(
                f'Unknown method "{self.method}".',
                did_you_mean(self.method, AUTH_FIELDS) or f"Use {_either(AUTH_FIELDS)}.",
                at="method",
            )
        needed, given = AUTH_FIELDS[self.method], self.model_fields_set - {"method"}
        if missing := sorted(needed - given):
            fail(f'Method "{self.method}" needs {_quoted(missing)}.')
        if extra := sorted(given - needed):
            fail(f'Method "{self.method}" has no field "{extra[0]}".', "Remove it.", at=extra[0])
        return self


class Connection(StrictModel):
    tool: str
    auth: Auth
    allow: Annotated[list[AllowEntry], Field(min_length=1)] | None = None
    allow_logs: Annotated[list[Text], Field(min_length=1)] | None = None
    host: Text | None = None
    url: Text | None = None
    database: Text | None = None
    bucket: Text | None = None
    sender: Text | None = None


class ConnectionsFile(FileModel):
    connections: dict[Name, Connection]


# --- The main config ---


class PathsModel(StrictModel):
    connections: Text
    pipelines: Annotated[list[Text], Field(min_length=1)]
    systems: Annotated[list[Text], Field(min_length=1)]
    exclude: Annotated[list[Text], Field(min_length=1)] | None = None


class SubmitterConfig(StrictModel):
    token: Secret
    systems: Annotated[list[Name], Field(min_length=1)]


class MainFile(FileModel):
    paths: PathsModel
    submitters: Annotated[dict[Text, SubmitterConfig], Field(min_length=1)]
    database: Text = "polyidus.db"


# --- Checking, and explaining what is wrong ---


def check[M: BaseModel](
    model: type[M], data: Any, document: Document, at: DataPath = ()
) -> tuple[M | None, list[Problem]]:
    """``data`` as a ``model``, or its problems. ``at`` is where it is in the document."""
    try:
        checked, problems = model.model_validate(data), []
    except ValidationError as e:
        checked, problems = None, [_explain(error, model, document, at) for error in e.errors()]
    # Pydantic accepts an empty optional field, but "logs:" with nothing after it is a mistake.
    known = {(p.line, p.where) for p in problems}
    for path in _without_value(data, at):
        problem = document.problem(path, "This has no value.", "Add one, or leave the field out.")
        if (problem.line, problem.where) not in known:
            problems.append(problem)
    return (None, problems) if problems else (checked, [])


def _without_value(data: Any, at: DataPath) -> Iterator[DataPath]:
    if isinstance(data, dict | list):
        for key, value in data.items() if isinstance(data, dict) else enumerate(data):
            if value is None:
                yield (*at, key)
            else:
                yield from _without_value(value, (*at, key))


def _explain(error: ErrorDetails, model: type, document: Document, at: DataPath) -> Problem:
    """Pydantic's error in plain words. Values are never repeated, except names."""
    is_key = error["loc"][-1:] == ("[key]",)
    inside = tuple(p for p in error["loc"] if p != "[key]")
    path = (*at, *inside)
    ctx = error.get("ctx", {})
    match error["type"]:
        case "polyidus":
            if ctx["at"]:
                path = (*path, ctx["at"])
            return document.problem(path, ctx["message"], ctx["hint"])
        case "missing":
            return document.problem(path, f'Missing "{path[-1]}".')
        case "extra_forbidden":
            return _unknown_field(str(path[-1]), _fields_at(model, inside[:-1]), document, path)
        case "string_type":
            hint = None
            if not isinstance(error["input"], dict | list | None):
                hint = "Add quotes around the value."
            return document.problem(path, "This must be text.", hint)
        case "string_too_short":
            return document.problem(path, "This must not be empty.")
        case "string_too_long":
            return document.problem(path, f"This can have at most {ctx['max_length']} characters.")
        case "list_type":
            return document.problem(path, "This must be a list.", 'Start each entry with "- ".')
        case "too_short":
            return document.problem(
                path, "This must not be empty.", "Add an entry, or leave the field out."
            )
        case "model_type" | "dict_type" | "model_attributes_type":
            hint = "Write {} if there are no details yet." if error["input"] is None else None
            return document.problem(path, "This must contain fields, such as name: value.", hint)
        case "bool_type":
            return document.problem(path, "This must be true or false.")
        case "literal_error":
            return document.problem(path, f"This must be {ctx['expected']}.")
        case "int_type":
            return document.problem(path, "This must be a whole number.")
        case _:
            what = "name" if is_key else "value"
            return document.problem(path, f"This {what} is not valid: {error['msg']}.")


_ALLOWED_HERE = {
    PipelineFile: "a pipeline file",
    SystemFile: "a system file",
    ConnectionsFile: "the connections file",
    MainFile: "the main config",
}
_SECTIONS = {"datasets", "processes", "systems", "connections", "paths", "submitters"}


def _unknown_field(name: str, owner: Any, document: Document, path: DataPath) -> Problem:
    if name in _SECTIONS and owner in _ALLOWED_HERE:
        hint = 'Put it in a file listed under "paths".' if owner is MainFile else None
        return document.problem(path, f'"{name}" is not allowed in {_ALLOWED_HERE[owner]}.', hint)
    known = [f.alias or n for n, f in owner.model_fields.items()] if owner else []
    return document.problem(path, f'Unknown field "{name}".', did_you_mean(name, known))


def _fields_at(annotation: Any, path: DataPath) -> Any:
    """The model that describes ``path``, to suggest a field that it does have."""
    for part in path:
        annotation = _plain(annotation)
        if get_origin(annotation) is list:
            annotation = get_args(annotation)[0]
        elif get_origin(annotation) is dict:
            annotation = get_args(annotation)[1]
        elif isinstance(annotation, type) and issubclass(annotation, BaseModel):
            fields = {f.alias or n: f for n, f in annotation.model_fields.items()}
            annotation = fields[str(part)].annotation
        else:
            return None
    annotation = _plain(annotation)
    return (
        annotation if isinstance(annotation, type) and issubclass(annotation, BaseModel) else None
    )


def _plain(annotation: Any) -> Any:
    """Without ``Annotated`` and ``| None``."""
    while True:
        origin = get_origin(annotation)
        if origin is Annotated:
            annotation = get_args(annotation)[0]
        elif origin in (Union, UnionType):
            annotation = next(a for a in get_args(annotation) if a is not NoneType)
        else:
            return annotation


def _quoted(names: list[str]) -> str:
    return " and ".join(f'"{n}"' for n in names)


def _either(names: Any) -> str:
    *most, last = sorted(names)
    return f"{', '.join(most)}, or {last}"
