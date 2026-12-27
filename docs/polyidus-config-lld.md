# Configuration: Low-Level Design

**Status:** design agreed 2026-12-27. Part A (loading, `validate`, `serve`) is
built. Part B (`graph`, `trace`) is not.

This document describes the code that loads and checks Polyidus configuration.
The file format itself is defined in `polyidus-config-spec.md`. If the two
disagree about the format, the spec is right.

---

## 1. Purpose

The code turns YAML files into one of two results:

- a **map** that the rest of Polyidus can trust, or
- a **list of problems**, each with a file, a line, and a suggested fix.

**Goals**

1. No other part of Polyidus reads YAML or checks configuration.
2. Every problem says where it is and how to fix it.
3. Checking a config connects to nothing and reads no secret values.
4. A new tool or rule can be added without changing existing checks.

**Not included**

- Connecting to tools, or checking that tables and columns exist. That is
  `polyidus doctor`.
- Reloading while running. A change needs a restart.
- Generating the JSON Schema for editors, and importing from dbt or OpenLineage.

## 2. Decisions

| # | Decision | Reason | Cost |
|---|---|---|---|
| C1 | Five steps, one file each | A fault is easy to locate, and each step is tested alone | More small files |
| C2 | The map lives in `core/` and knows nothing about YAML | Tracing and the agent need the map, not the files | Data is copied from file models into map types |
| C3 | Checks return problems instead of raising errors | Many problems can be shown at once | Every step must pass problems along |
| C4 | Stop after a step that finds errors | A broken file would make its names look unknown elsewhere | Users may need a second run |
| C5 | A tool without a connector is a warning | No connectors exist yet, so an error would reject every config | A config can be valid while some evidence cannot be read |
| C6 | Secrets are read only by `serve` | `validate` can run on pull requests | A missing secret is found at startup, not by `validate` |
| C7 | The old format is removed | Only our example and tests use it | None outside this repository |

## 3. Structure

```
src/polyidus/
  config/                 replaces config.py
    __init__.py           exports load, Config, LoadResult
    loader.py             runs the steps in order
    files.py              step 1: find
    yaml_reader.py        step 2: read
    models.py             step 3: check each file alone
    rules.py              step 4: check files together
    tools.py              what is known about each tool
    problems.py           Problem and Severity
    secrets.py            SecretRef
  core/
    system_map.py         step 5: SystemMap
    trace.py              walks the map backward
  cli.py                  adds validate, graph, trace
```

**Dependencies** point one way:

```
cli ──► config ──► core
 └────► triggers ──► config, core
```

`core/` never imports `config/`. A test checks this.

## 4. The flow

```mermaid
flowchart LR
    M[polyidus.yaml] --> F[1. Find]
    F --> R[2. Read]
    R --> S[3. Check each file alone]
    S --> X[4. Check files together]
    X --> B[5. Build]
    B --> OK[Config with SystemMap]
    F & R & S & X -.errors.-> P[Problems]
```

The main config is read and checked first, because it says where the other files
are. All other files then pass through the steps together.

| Step | In | Out | Catches |
|---|---|---|---|
| 1. Find | `paths` | Files, each with a kind | Missing paths, links that lead outside, one file used as two kinds |
| 2. Read | One file | Data and line numbers | Broken YAML, repeated keys, anchors and aliases, oversized files |
| 3. Check alone | Data | Typed objects | Unknown fields, wrong values, sections not allowed in this kind of file |
| 4. Check together | All typed objects | Problems | Unknown names, duplicates, fields wrong for the tool, forbidden access |
| 5. Build | Checked objects | `SystemMap` | Nothing; it runs only if there are no errors |

**Stopping (C4).** Within a step, all files are checked and all problems are kept.
If any is an error, later steps do not run, and the output says which checks were
skipped. Warnings never stop the process.

## 5. Types

### 5.1 Problems

```python
class Severity(StrEnum):
    ERROR = "error"        # wrong or unsafe; Polyidus will not start
    WARNING = "warning"    # valid but incomplete

@dataclass(frozen=True)
class Problem:
    severity: Severity
    file: str              # relative to the main config, with "/" everywhere
    line: int | None
    where: str             # "convert-currency.reads"
    message: str           # 'Unknown dataset "exchange-rate".'
    hint: str | None       # 'Did you mean "exchange-rates"?'
```

### 5.2 Results

```python
class Step(StrEnum):
    FIND = "find"
    READ = "read"
    CHECK_ALONE = "check_alone"
    CHECK_TOGETHER = "check_together"

@dataclass(frozen=True)
class LoadResult:
    config: Config | None       # None if there is any error
    problems: list[Problem]
    files: list[SourceFile]     # for the summary in validate
    failed_step: Step | None    # the step that stopped; None on success

@dataclass(frozen=True)
class Config:
    database: Path
    submitters: Mapping[str, Submitter]     # each token is a SecretRef
    connections: Mapping[str, Connection]
    map: SystemMap
    fingerprint: str                        # identifies this exact config

def load(path: Path) -> LoadResult: ...
```

`load` is the only way in. It returns a `LoadResult` for every user mistake and
never raises for one, so an exception means a bug in Polyidus. `config` is `None`
exactly when there is an error, and `failed_step` is then set. A successful result
can still contain warnings.

Problems are sorted with errors first, then by file and line, so warnings never
hide an error. `fingerprint` is a SHA-256 hash of the relative paths
and contents of all loaded files. Each investigation will save it, to show which
config it used.

### 5.3 The map

```python
class SystemMap:                     # cannot be changed after it is built
    def start(self, system: str, feature: str) -> ColumnRef | None: ...
    def writers(self, dataset: str) -> tuple[Process, ...]: ...
    def expected_features(self, system: str) -> tuple[str, ...]: ...

@dataclass(frozen=True)
class ColumnRef:
    dataset: str
    column: str | None               # None: any column, because derives is missing
```

`start` and `expected_features` use the drift tool's names. `start` applies
`rename`. For example, `start("fraud", "avg_amt")` returns
`user-features-offline.avg_amount_30d`. It returns `None` for a feature that is not
in the config: the drift run is still accepted, but there is nowhere to start
tracing. The report must say so.

## 6. The parts in detail

### 6.1 `files.py`

- Paths start from the folder that contains `polyidus.yaml`.
- Folders are searched fully. Hidden entries and `exclude` matches are skipped.
- Each path is resolved to its real location. A link that leads outside its listed
  folder is an error.
- Each file gets a kind: `connections`, `pipeline`, or `system`.
- Files are sorted, so output is the same on every machine.

### 6.2 `yaml_reader.py`

PyYAML's `SafeLoader` creates only plain data and cannot run code. We build on it
because by default it forgets line numbers, keeps only the last of two repeated
keys, and accepts aliases.

```python
@dataclass(frozen=True)
class Document:
    file: SourceFile
    data: dict[str, Any]
    lines: Mapping[tuple[str | int, ...], int]
```

`lines` connects a position in the data to a line in the file:

```
("processes", "convert-currency", "reads", 1)  →  12
```

If a position has no line, such as a missing field, the closest parent is used.
A file may be at most 1 MB.

### 6.3 `models.py`

Pydantic models for each kind of file. All reject unknown fields.

```python
class ProcessModel(StrictModel):
    reads: list[Name] = []
    writes: list[Name] = []
    covers: dict[Name, Duration] = {}
    derives: dict[ColumnName, list[ColumnName]] = {}
    runs: list[LocationModel] | None = None
    ...
```

**Locations are only partly checked here.** The right fields depend on the tool,
which is named in another file. `LocationModel` checks `connection` and keeps the
other fields for step 4.

**Messages.** Pydantic errors are translated into plain language. For example,
"Extra inputs are not permitted" becomes `Unknown field "log"`, with the closest
known field as the hint. A field with nothing after it is also reported, because
Pydantic would accept it as left out. A Pydantic error contains the position in the data, which
`lines` turns into a line number.

### 6.4 `tools.py`

One entry per tool:

```python
TOOLS = {
    "postgres": Tool(
        kind="table",
        address={"host", "database"},
        auth={"password"},
        locations={
            Purpose.DATA: TableLocation,
            Purpose.RUNS: RunHistoryLocation,
            Purpose.CHANGES: ChangeHistoryLocation,
        },
        connector_built=False,
    ),
    "redis": Tool(
        kind="key-value",
        address={"host"},
        auth={"password"},
        locations={Purpose.DATA: KeyValueLocation},
        connector_built=False,
    ),
}
```

A **location class** is a type from the spec, such as table. All tools of that type
share it. It defines the fields and decides whether `allow` permits a location:

```python
class TableLocation(Location):
    table: str
    time_column: str | None = None

    def allowed_by(self, connection: Connection) -> bool: ...
```

`rules.py` calls `allowed_by` without knowing which kind of location it has.

`connector_built` becomes `True` when a tool's connector is added. Until then,
using the tool gives a warning (C5). `auth_built` does the same for `auth` methods.

### 6.5 `rules.py`

Each rule is one function. It takes all the files and returns problems:

```python
Rule = Callable[[Draft], Iterable[Problem]]

RULES: tuple[Rule, ...] = (names_are_unique, names_exist, access_is_allowed, ...)
```

`Draft` holds every typed object and where it was written.

| Rule | Severity |
|---|---|
| Names are unique across datasets and processes; also for systems and connections | Error |
| Names in `reads`, `writes`, `from`, and `connection` exist | Error |
| Nothing writes to an external dataset | Error |
| `covers` uses datasets in `reads`; `derives` uses those in `reads` and `writes` | Error |
| Connections have the right address and `auth` fields for the tool | Error |
| Locations have the right fields for the tool and kind of evidence | Error |
| Locations and columns are permitted by `allow` or `allow_logs` | Error |
| `rename` uses listed columns, and feature names are unique in a system | Error |
| `submitters` name systems that exist | Error |
| A dataset that is not external has a writer | Warning |
| A box has some evidence | Warning |
| Table, files, and document data has `time_column` | Warning |
| A system has `notify` | Warning |
| The tool's connector and `auth` method are built | Warning |

**One mistake gives one problem.** A rule skips anything that it cannot look up,
because another rule already reports it. An unknown connection, for example, is
not also reported as forbidden. If `reads` or `writes` contains an unknown name, the
`covers` and `derives` checks are skipped for that process. Otherwise one typo in
`reads` would also make every matching `derives` entry look wrong.

**One connector warning per connection.** The warning for a tool or `auth` method
that is not built appears once, at the connection, not at each box that uses it.
If the tool is not built, its `auth` method is not mentioned separately.

### 6.6 `secrets.py`

`SecretRef` holds a reference such as `env:LOKI_TOKEN`. Its form is checked in step
3. The value is read only when `read()` is called, which `validate` never does.

### 6.7 `trace.py`

It returns the route that tracing would follow. It reads no data.

1. Start at the feature's dataset and column.
2. Find the processes that write it. If some list the column in `derives`, follow
   only those.
3. From each process, follow the input columns in `derives`. If the column is not
   listed, follow every input.
4. Add the input's `covers` to the time already collected. Two steps of 30 and 1
   days mean searching 31 days back.
5. Stop at external datasets, at datasets without a writer, and when a route
   returns to a box it already contains.

If two routes reach the same box, the longer time is kept.

## 7. Example

`currency.yaml` contains `exchange-rate` instead of `exchange-rates`:

```yaml
  convert-currency:
    reads:  [raw-transactions, exchange-rate]    # line 12
    writes: [clean-transactions]
```

| Step | Result |
|---|---|
| 1. Find | `pipelines/payments/currency.yaml`, a pipeline file |
| 2. Read | Correct YAML. The name is recorded at line 12 |
| 3. Check alone | Passes. The name is well formed and could be in another file |
| 4. Check together | `names_exist` finds no such dataset and returns an error |
| 5. Build | Does not run |

```
ERROR  pipelines/payments/currency.yaml:12  convert-currency.reads
       Unknown dataset "exchange-rate". Did you mean "exchange-rates"?
```

## 8. Commands

| Command | Output |
|---|---|
| `polyidus validate` | All problems, then the loaded files with their counts |
| `polyidus graph` | The map as Mermaid, a text format that GitHub shows as a diagram |
| `polyidus trace SYSTEM FEATURE` | The route from section 6.7 |

All accept `--config`, which defaults to `polyidus.yaml`. They exit with 0 on
success, including when there are warnings, and 1 on errors. `graph` and `trace`
need a config without errors.

If a step stopped early, `validate` ends by saying so: "Checks between files were
skipped; fix this and run again."

There is no JSON output yet. The exit code is enough to block a pull request, and a
published format would be hard to change.

`polyidus serve` loads the config in the same way, logs warnings, and refuses to
start on errors.

## 9. Security

| Risk | Protection |
|---|---|
| YAML that runs code | Only plain data is created |
| YAML that expands to use all memory | Aliases are rejected; files are at most 1 MB |
| A link or path that reaches other files | Real locations are checked |
| Access granted from a pipeline file | Each kind of file accepts only its own sections |
| A secret pasted into a file | Rejected. The message never repeats the value |
| Secrets in errors or logs | Values in `auth` and `token` are never shown |

## 10. Changes to existing code

| Now | After |
|---|---|
| `config.py` | The `config/` package |
| Tokens are read while loading | `serve` reads them. The check for shared tokens moves there too |
| `DriftRunService(store, config)` | `DriftRunService(store, expected_features)`, because it uses nothing else |
| `systems:` with `drift_features` in `polyidus.yaml` | Files under `systems/`. Features are required, so the startup warning about missing ones is removed |
| `database` is relative to where the command runs | Relative to `polyidus.yaml` |
| `examples/drift-run/polyidus.yaml` | Rewritten in the new format |

The drift-run endpoint, its responses, and the database tables do not change.

## 11. Patterns used

| Pattern | Meaning | Where |
|---|---|---|
| Single responsibility | Each part has one reason to change | One file per step |
| Open/closed | Add without editing what works | `TOOLS` and `RULES` |
| Facade | One simple entrance to a complex part | `load` |
| Polymorphism | Different types answer the same question in their own way | `Location.allowed_by` |
| Parse, don't validate | Checked data gets its own type, so nobody checks it again | `SystemMap` |
| Dependency inversion | Important code does not depend on details such as file formats | `core/` |

**Alternatives considered**

| Alternative | Why not |
|---|---|
| Keep one `config.py` | It would mix file search, YAML, rules, and the graph |
| Put cross-file checks in Pydantic validators | A validator sees one model at a time, and line numbers would be hard to give |
| `ruamel.yaml` for line numbers | PyYAML can give them, and we already use it |
| `networkx` for the graph | We need only a backward walk, which is little code |
| Continue after errors | Names in a broken file would be reported as unknown |

## 12. Tests

The individual cases are in `polyidus-config-tests.md`.

| Level | Covers |
|---|---|
| Each step | Its own inputs and problems, including line numbers |
| Each rule | Break one thing in a valid config; check for exactly one problem |
| Full example | The spec's fraud config loads without errors |
| Trace | Several inputs, several writers, loops, missing `derives`, added-up time |
| Security | Links leading outside, aliases, `connections` in a pipeline file, secrets in messages |
| Existing tests | Drift-run behavior stays the same |

The fraud example will be stored in `examples/fraud-config/`, so users and tests
use the same files.

## 13. Build order

| Part | Build | Done when |
|---|---|---|
| A | Steps 1 to 5, `validate`, and the change to `serve` | The fraud example passes, each rule has a test, and drift runs still work |
| B | `trace.py`, `graph`, and `trace` | Tracing `avg_amt` gives the route in section 10 of the spec |

The user tries `validate` on their own config between A and B.
