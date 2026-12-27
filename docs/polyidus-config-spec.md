# Polyidus Configuration Specification

**Status:** format agreed 2026-12-26, version 1. `validate`, `graph`,
`trace`, and `serve` are built. `doctor` and all connectors are not.

This document defines the files that describe a feature pipeline to Polyidus,
from data sources to online and offline feature stores. Polyidus uses them to
trace a drifted feature backward to its cause, and to decide what it may read.

- To write your first config, read sections 1 to 4.
- To look something up, go to sections 5 to 9.
- For a complete example, see section 10.

**Rule** means enforced: breaking one is an error. **Convention** means advice.

---

## 1. The idea

A pipeline is a graph made from two kinds of box:

- A **dataset** holds data: a table, topic, file, or online store.
- A **process** moves or changes data: a job, stream processor, or service.

Processes read datasets and write datasets. Those are the only connections.

```
raw-transactions ──┐
                   ├─► convert-currency ─► clean-transactions ─► build-features ─► user-features-offline
exchange-rates ────┘
```

A **system** is an ML model. It names the features that the model uses, which is
where tracing starts.

Each box can say where to find **evidence** about itself:

| Evidence | Question it answers | Belongs to |
|---|---|---|
| `data` | What do the values look like, now and before? | Datasets |
| `changes` | Did the code, settings, or schema change? | Both |
| `runs` | Did it run, when, and did it succeed? | Processes |
| `logs` | What did it say while running? | Processes |

A **connection** says how to reach a tool, such as a warehouse, and what may be
read from it. Every evidence tool has a **type**, such as table or stream, and all
tools of one type are described in the same way (section 7.4).

## 2. Principles

New fields and rules are judged against these.

1. **Describe what exists, not how to investigate it.**
2. **Say each fact once.** Only processes declare arrows, so two boxes cannot
   disagree about one.
3. **One way to write each thing.** There are no shorthand forms.
4. **Never guess silently.** A mistake is an error. A gap is shown in the report.
5. **Start small and add detail.** Boxes and arrows alone are a valid config.
6. **No secrets and no code.** Files are plain data and safe to review.
7. **Few core words.** Location fields depend on the type of tool, not on the
   tool. Settings for one tool belong in its connection.

## 3. Choosing the boxes

| Question | Test |
|---|---|
| Is it a dataset? | Can you ask "what values does it hold?" |
| Is it a process? | Does it run, and can someone change it? |
| One dataset or two? | Two, if one can be wrong while the other is right |
| One process or two? | Two, if you can check the data between them, or they run or deploy separately |
| Where do I stop? | At the original source, or where your access ends. Mark that dataset `external: true` |

**Tools are connections, not boxes.** Airflow is a connection; an Airflow job is
a process. Kafka is a connection; a topic is a dataset.

**Event logs are datasets.** Clickstream data that feeds features belongs under
`datasets`. Only messages from running software belong under `logs`.

| Pattern | How to describe it |
|---|---|
| Batch job (Spark, dbt, SQL) | One process per job or model |
| Stream processor | A process without `runs` |
| Job with several steps | One process per step, each with its own `task` |
| Cron job or custom script | A process; use `logs` or a run-history table |
| Change data capture | A process that reads a table and writes a topic |
| Vendor file or API | A dataset with `external: true` |
| Online and offline stores | Two datasets |
| Copying offline to online | A process between them |
| One job that writes both stores | One process with two `writes` |
| No feature store | The feature table is the last dataset |
| Features computed during a request | The service is a process; its saved feature log is a dataset |
| Job that updates its own table | A process that reads and writes it |
| Very large dbt project | Start with one process; split it later |

## 4. Writing a config

Start at one model and work backward. Do not document the whole company. Each
level is useful before the next one is written.

**Level 1: connected.** *What writes this dataset, and what does that read?*
Polyidus can show the path.

```yaml
version: 1
datasets:
  raw-transactions: { external: true }
  exchange-rates: { external: true }
  clean-transactions: {}
processes:
  convert-currency:
    reads:  [raw-transactions, exchange-rates]
    writes: [clean-transactions]
```

**Level 2: locatable.** *Where would I look at this data?* Polyidus can find
where the shift began.

```yaml
  clean-transactions:
    data: { connection: warehouse, table: clean.transactions, time_column: created_at }
```

**Level 3: explainable.** *If this job broke, where would I look?* Polyidus can
look for the reason.

```yaml
  convert-currency:
    # reads and writes as above
    runs:
      - { connection: airflow, job: convert_currency }
    changes:
      - { connection: github, repo: acme/pipelines, path: convert/ }
    logs:
      - { connection: loki, labels: { app: convert-currency } }
```

**Level 4: precise.** *How much of each input does an output use, and which columns
produce it?* Polyidus searches the right period and only the relevant columns.

```yaml
  build-features:
    reads:  [clean-transactions]
    writes: [user-features-offline]
    covers: { clean-transactions: 30d }
    derives:
      user-features-offline.avg_amount_30d: [clean-transactions.amount_usd]
```

Read `covers` as "input: how much of its past each output uses", and `derives` as
"output column: [input columns it is calculated from]".

## 5. Files and folders

```
polyidus-config/
  polyidus.yaml              main config; points to everything below
  connections.yaml           how to reach tools, what may be read
  pipelines/                 datasets and processes
    payments/
      ingestion.yaml
      currency.yaml
    features/
      user-features.yaml
  systems/
    fraud.yaml               which features a model uses
```

### 5.1 `paths`

`polyidus.yaml` lists the other files. Its `database` and `submitters` settings
are described in the LLD.

```yaml
version: 1
paths:
  connections: connections.yaml
  pipelines:   [pipelines/]
  systems:     [systems/]
  exclude:     ["**/drafts/**"]
```

| Key | Value | Required | Its files may contain |
|---|---|---|---|
| `connections` | One file | Yes | `connections` |
| `pipelines` | List of files or folders | Yes | `datasets`, `processes` |
| `systems` | List of files or folders | Yes | `systems` |
| `exclude` | List of patterns to skip | No | |

**Rules**

- Every file starts with `version: 1`.
- A file may contain only the sections allowed for its path. Access therefore
  cannot be granted from a pipeline file.
- Relative paths, including `database`, start from the folder that contains
  `polyidus.yaml`.
- Folders are searched with all their subfolders. Only `.yaml` files are loaded.
- `*` matches within one folder or file name. `**` matches any number of folders.
- Every listed path must exist, and every pattern must match something. This does
  not apply to `exclude`.
- Hidden files and folders, starting with `.`, are skipped.
- A link must not lead outside the listed folder that contains it.
- A file matched twice is loaded once. A file matched as two different kinds is
  an error.

**Conventions**

- One pipeline file covers related steps owned by one team.
- The team that writes a dataset defines it. Other teams refer to it by name.

### 5.2 Other layouts

By team. A new team's folder is found automatically:

```yaml
paths:
  connections: platform/connections.yaml
  pipelines: ["teams/*/pipelines/"]
  systems:   ["teams/*/systems/"]
```

By environment. Use one main config each, such as `polyidus.dev.yaml` and
`polyidus.prod.yaml`, sharing `pipelines` and `systems` but naming different
connection files. Choose one with `polyidus serve --config`.

Across repositories. Place each repository on the Polyidus machine and list its
folder. Polyidus does not download repositories.

### 5.3 How files combine

All files are joined into one map before names are checked. There are no imports,
and any file can use a name defined in another.

Files never override each other. Defining a name twice is an error that shows
both places, so load order does not matter. Moving a box to another file changes
nothing.

## 6. Names, text, and time

**Rules**

- Names of datasets, processes, systems, and connections use lowercase letters,
  digits, and hyphens. They start with a letter and have at most 63 characters.
- A name is unique across all datasets and processes together. Systems and
  connections are each unique among themselves.
- A column is written `dataset.column`. The first dot separates them; the column
  is spelled exactly as in the source.
- Durations are a positive whole number and a unit: `15m`, `1h`, `30d`.
- `time_column` is when the event happened, not when the row was loaded. With
  load time, a backfill of old data looks like a sudden change.
- Times without a timezone are read as UTC.

**Conventions**

- Name datasets after what they hold: `exchange-rates`.
- Name processes after what they do, or after the service: `convert-currency`,
  `payments-service`.
- Leave tools and environments out of names. `prod-snowflake-orders` becomes
  wrong after a migration.

**YAML restrictions**

| Restriction | Reason |
|---|---|
| Unknown fields are errors | A misspelled `log:` would silently remove evidence |
| Repeated keys are errors | YAML would silently keep only the last |
| Anchors and aliases are not allowed | They hide what is written |
| A field with nothing after it is an error | It looks configured, but does nothing |
| Text must be text: write `"NO"`, not `NO` | YAML reads `NO` as `false` |

Quote text that starts with `*`, ends with `:`, or could be read as a number,
date, or true/false value.

## 7. Field reference

### 7.1 Dataset

| Field | Value | If left out |
|---|---|---|
| `data` | One location | Its values cannot be checked |
| `changes` | List of locations | Schema changes cannot be checked |
| `external` | `true` or `false` | `false` |
| `owner` | Text | The report cannot name a contact |
| `description` | Text, up to 500 characters | Nothing is lost |

A dataset with no details is written `name: {}`.

`external: true` means tracing stops here on purpose. No process in the map may
write to an external dataset.

### 7.2 Process

| Field | Value | If left out |
|---|---|---|
| `reads` | List of dataset names | It has no inputs in the map |
| `writes` | List of dataset names | It has no outputs in the map |
| `runs` | List of locations | Failed or late runs cannot be checked |
| `changes` | List of locations | Code and setting changes cannot be checked |
| `logs` | List of locations | Messages cannot be checked |
| `covers` | Input dataset: duration | Only the latest input is assumed to matter |
| `derives` | Output column: list of input columns | Every input is followed, with less certainty |
| `owner`, `description` | As for datasets | As for datasets |

**Rules**

- At least one of `reads` and `writes` is required.
- Lists are always written as lists, even with one entry, and are never empty.
- In `derives`, output columns belong to datasets in `writes`, and input columns
  to datasets in `reads`.
- In `covers`, every dataset is in `reads`.

`covers` is set for each input, because one job often joins a long history with a
current lookup table:

```yaml
reads:  [clean-transactions, merchants]
covers: { clean-transactions: 30d, merchants: 1d }
```

If an input is not listed, only its latest data is assumed to matter.

`derives` may be partial. Columns that are not listed are traced through every
input.

### 7.3 System

| Field | Value | Required |
|---|---|---|
| `features` | List of feature groups | Yes |
| `notify` | List of places to send reports | No; without it, reports are only saved |

Each feature group has:

| Field | Value | Required |
|---|---|---|
| `from` | The dataset that the drift tool measured | Yes |
| `columns` | List of its feature columns | Yes |
| `rename` | Drift tool's name: column name | No |

The system name matches `system` in drift requests. Together, the features are
what each drift run should contain; an absent one is recorded as `missing`.

Use `rename` when the drift tool reports a different name. Here it reports
`avg_amt`:

```yaml
features:
  - from: user-features-offline
    columns: [avg_amount_30d]
    rename: { avg_amt: avg_amount_30d }
```

**Rules**

- Every column in `rename` also appears in `columns`.
- A feature name, after renaming, appears once per system. Otherwise Polyidus
  would not know where to start.

`notify` says who receives the reports about this model:

```yaml
notify:
  - { connection: slack, channel: "#fraud-alerts" }
  - { connection: email, to: fraud-oncall@example.com }
```

| Tool | Field |
|---|---|
| `slack` | `channel`, in quotes because `#` starts a comment |
| `email` | `to`, one address |

A report is saved before it is sent, so a failed delivery can be tried again.
Destinations come only from these files. The LLM never chooses one.

### 7.4 Locations and types

A location is `connection`, which names a connection, plus fields that depend on
the **type** of its tool. Users write the tool in the connection; Polyidus knows
the type.

**Types for `data`**

| Type | How it is read | Location fields | Compare with the past? |
|---|---|---|---|
| Table | Query rows and columns | `table`; `time_column` (optional) | Yes, with `time_column` |
| Files | Read files at a path | `path`, `format`; `time_column` (optional) | Yes, with `time_column`, if old files are kept |
| Stream | Read messages in order | `topic` | Only while messages are kept |
| Key-value | Look up by key | `namespace` | Usually not |
| Document | Query nested records | `collection`; `time_column` (optional) | Yes, with `time_column` |

**Types for other evidence**

| Type | Used for | Location fields |
|---|---|---|
| Job runner | `runs` | `job`; `task` (optional) |
| Run-history table | `runs` | `table`, `job` |
| Code repository | `changes` | `repo`; `path`, `environment` (optional) |
| Log store | `logs` | `labels` |
| Job runner logs | `logs` | `job`; `task` (optional) |
| Change-history table | `changes` | `table`, `subject` |

- `path` for files is a file or folder inside the connection's bucket or root
  folder. It must not contain `..`.
- `format` is `parquet`, `csv`, or `json`.
- `namespace` is the group of keys that holds the dataset: a key prefix in Redis,
  or a table name in DynamoDB and Cassandra.
- `job` is the tool's own name for the job, such as an Airflow DAG ID. In a
  run-history table, it is the value in the `job` column.
- `task` is one step of a job. Use it when a job contains several processes.
- `path` for a code repository is a file or folder in it. Without it, every change
  in the repository counts.
- `environment` is a deployment environment, such as `production`.
- `labels` are name and value pairs that identify a program's messages. Each
  connector translates them, for example to a log group in CloudWatch.
- `subject` is the value in the `subject` column of a change-history table.

Run-history and change-history tables use table tools, such as `postgres`.

**Job runners.** A job runner starts jobs and remembers how they went. When one
Airflow DAG contains several processes, each names its own task. Otherwise a
failure in one would look like a failure in all of them:

```yaml
convert-currency:
  runs:
    - { connection: airflow, job: daily_pipeline, task: convert_currency }
build-features:
  runs:
    - { connection: airflow, job: daily_pipeline, task: build_features }
```

If one runner starts a job in another, point to the one that knows when the job
was due. Both can be listed.

**Run-history tables.** Use one when jobs are started by cron or custom scripts, or
by a tool that has no connector:

```yaml
runs:
  - { connection: warehouse, table: ops.job_runs, job: convert_currency }
```

The table has one row per run and these column names. If yours differ, create a
database view that renames them.

| Column | Required | Value |
|---|---|---|
| `job` | Yes | Job name |
| `started_at` | Yes | Time the run started |
| `ended_at` | Yes | Time it ended; empty while running |
| `status` | Yes | `success`, `failed`, or `running` |
| `scheduled_at` | No | Time it was due |
| `rows_written` | No | Number of rows written |

`polyidus doctor` checks the columns; `validate` cannot, because it connects to
nothing.

**Stream processors have no `runs`.** They start once and keep going, so there is no
separate run to check. Use `logs` and `changes`.

**Code repositories.** Changes count from the time they took effect:

- **With `environment`**, that is when the code was deployed there. This works only
  if the team records its deployments in the repository tool.
- **Without it**, that is when the code was merged into the main branch. The report
  then says "merged", never "went live".

Use `environment` when code goes live long after it is merged. Otherwise the real
cause can look too early.

```yaml
changes:
  - { connection: github, repo: acme/payments, path: src/, environment: production }
  - { connection: github, repo: acme/payments, path: uv.lock, environment: production }
```

The second entry finds library upgrades, which a path to the source folder misses.

Polyidus reads the title, changed file names, time, and link. It does not read the
code, and reports do not name authors.

**Change-history tables.** Use one for changes recorded elsewhere, such as feature
flags, manual settings, or another deployment tool:

```yaml
changes:
  - { connection: warehouse, table: ops.changes, subject: convert-currency }
```

The table has one row per change and these column names. If yours differ, create a
database view that renames them.

| Column | Required | Value |
|---|---|---|
| `subject` | Yes | What was changed |
| `changed_at` | Yes | Time the change took effect |
| `summary` | Yes | What changed, in a few words |
| `url` | No | Link to the details |

**Database schemas.** Point the dataset to its migration files. Some migration tools
store only the current version and no history, so their table cannot be used:

```yaml
changes:
  - { connection: github, repo: acme/payments, path: migrations/ }
```

**Logs.** The question is what a process says now that it did not say before. The
connector groups similar messages into patterns, replacing the parts that change
with `<*>`:

| Pattern | Before | During | First seen |
|---|---|---|---|
| `rate missing for <*>, using 1.0` | 0 | 41,200 | December 18, 02:01 |

- Messages of every level are read, because a useful one may be logged as INFO.
- Only patterns that are new or much more frequent are returned.
- All changing values are hidden. Text that looks like an email address, card
  number, or token is masked too, because a value that never changes would
  otherwise stay in the pattern.
- If there are too many messages, a sample is read and the report says so.

**Job runner logs.** Use these when the job runner keeps its own logs and there is
no log store:

```yaml
logs:
  - { connection: airflow, job: daily_pipeline, task: convert_currency }
```

`runs` does not include logs. They must be listed here, and the connection must
allow them with `allow_logs` (section 7.5).

**Tools**

| Type | First tool in v1 | Others of the same type |
|---|---|---|
| Table | `postgres`, then one cloud warehouse | MySQL, BigQuery, Snowflake |
| Files | `s3` | GCS, Azure storage, local disk |
| Stream | `kafka` | Kinesis |
| Key-value | `redis` | DynamoDB, Cassandra |
| Document | None; after v1 | MongoDB, Firestore |
| Job runner | `airflow` | Dagster, Prefect, Databricks Jobs, AWS Glue, dbt Cloud, Kubernetes CronJobs, GitHub Actions |
| Run-history table | `postgres` | Any table tool |
| Change-history table | `postgres` | Any table tool |
| Code repository | `github` | GitLab, Bitbucket |
| Log store | `loki` | Elasticsearch, CloudWatch, Datadog |
| Job runner logs | `airflow` | Other job runners that keep logs |

Dataset types are planned in the order shown. **No connector is built yet.** A
type being in the format does not mean that every tool of that type works.
`validate` warns about a tool that has no connector yet. The config still loads and
tracing can pass through the box, but the report says that it could not be checked.

`slack` and then `email` deliver reports. They are not evidence, so they have no
type.

**When to add a type.** Two tools share a type if they need the same location
fields and can answer the same questions. Add a type only for a tool that fails
this test. A new tool of an existing type needs only a connector.

### 7.5 Connection

| Field | Value | Required |
|---|---|---|
| `tool` | A tool from section 7.4 | Yes |
| `host`, `url`, `database`, `bucket`, `sender` | Text | Depends on the tool |
| `auth` | `method`, and the fields that method needs | Yes |
| `allow` | List of what may be read or, for `slack` and `email`, where reports may be sent | No; without it, nothing is allowed |
| `allow_logs` | List of jobs whose logs may be read. Job runners only | No; without it, no logs may be read |

**`auth` methods**

`auth` is how Polyidus proves who it is. Use an account made only for Polyidus,
read-only and limited to the data it needs.

| `method` | Other fields | Use it when | Built |
|---|---|---|---|
| `password` | `user`, `secret` | The tool has its own user accounts | First |
| `token` | `secret` | The tool issues access tokens | First |
| `workload_identity` | None | The cloud that runs Polyidus can recognize it, so no secret is stored | With the first cloud warehouse |
| `github_app` | `app_id`, `secret` (its private key) | A company gives access to GitHub without using a person's account | Later |

`method` is always written. Otherwise a forgotten secret would look the same as a
login that needs none.

**Rules**

- `auth` has exactly the fields its method needs. `validate` rejects a method
  that the tool does not support, and warns about one that is not built yet.
- `secret` is a reference: `env:NAME` for an environment variable, or
  `file:/path` for a file. A written-out secret is an error.
- `allow` entries match the location's main field: `table`, `path`, `topic`,
  `namespace`, `collection`, `job`, `repo`, `labels`, `channel`, or `to`. For a code repository,
  that is `repo`; for run-history and change-history tables, it is `table`.
- For table tools, `allow` entries name columns too: `schema.table.column`. A table
  name alone is an error. Use `.*` to allow every column on purpose.
- Every table column that the map uses must be allowed: `time_column`, columns in
  `features` and `derives`, and the required columns of history tables.
- `allow_logs` is separate from `allow`, because logs are the most sensitive
  evidence. A job in `logs` must match `allow_logs`; a job in `runs` must match
  `allow`.
- `*` in an `allow` or `allow_logs` entry matches any text. It is not accepted in a
  location.
- For `labels`, a location is allowed if it includes every label of at least one
  entry. It may add labels to narrow the search.

**Column limits.** List the columns of any table that holds private data:

```yaml
allow:
  - clean.transactions.amount_usd    # only these two columns
  - clean.transactions.created_at
  - "raw.exchange_rates.*"           # every column of this table
  - "features.*"                     # every table and column in this schema
```

Columns that are not listed are never read. If `derives` is missing, only the
allowed columns are checked, and the report says that others were not. `*` also
allows columns that are added later, so use it only for tables that should never
hold private data.

There is no `type` field, because the tool already decides it. Moving to another
tool of the same type changes the connection, and any table names that differ. The
rest of the map stays the same.

## 8. Security

**Reading something needs two agreements:** a box must point to it, and the
connection must allow it. These files can have different owners.

| Risk | Protection |
|---|---|
| Secrets in files | Only references are accepted, and only in `connections.yaml` and `polyidus.yaml` |
| A pipeline author adds a private table or column | The connection's `allow` list refuses it |
| An investigation reads unrelated data | It reaches only boxes upstream of the drifted feature |
| A bug in Polyidus | The account given in `auth` should be read-only and limited to the same data |
| Code or queries in config | Files are plain data; there are no query, template, or script fields |
| Private data in logs | Results are message patterns with counts and hidden values, never raw lines. Masking is not perfect. Job runner logs need `allow_logs` |
| Private code reaches the LLM | Only titles, file names, times, and links of changes are read |
| Instructions planted in logs, change titles, or descriptions | Treated as information, never as commands |
| Internal addresses reach the LLM | It sees box names, not hosts or credentials |
| Reports sent to the wrong audience | The connection's `allow` list names the channels and addresses that may be used |
| Unclear past access | Each investigation records the config it used |

**Protect `polyidus.yaml` like `connections.yaml`.** Whoever edits it can point to
a different connections file. With GitHub, assign reviewers in `CODEOWNERS` and
require their approval through branch protection:

```
/polyidus.yaml       @acme/platform-team
/connections.yaml    @acme/platform-team
/pipelines/payments/ @acme/payments-team
/systems/            @acme/ml-team
```

## 9. Checking and changing configs

### 9.1 `polyidus validate`

It connects to nothing and reads no secret values, so it can run on every pull
request. It runs the same steps as startup:

1. Read `polyidus.yaml`.
2. Find the files in `paths` and remove those in `exclude`.
3. Check each file's syntax, fields, and allowed sections.
4. Join the files into one map.
5. Check names, duplicates, and access across files.

All problems in a step are reported together. If a step finds errors, the later
steps do not run, because a broken file would make its names look unknown in
others. Fix the problems and run it again.

**Errors** mean the config is wrong or unsafe. Polyidus does not start, because a
map with a missing file could blame the wrong cause.

**Warnings** mean it is valid but incomplete:

- A dataset that is not external and that nothing writes: tracing stops there.
- A box with no evidence at all.
- A table, files, or document `data` location without `time_column`.
- A tool or login method that Polyidus cannot use yet.
- A system without `notify`: nobody is told about its reports.
- A listed folder with no config files, or a `.yml` file that will not load.

Each message gives the place, the problem, and the fix:

```
ERROR  pipelines/payments/currency.yaml:12  convert-currency.reads
       Unknown dataset "exchange-rate". Did you mean "exchange-rates"?

ERROR  pipelines/features/user-features.yaml:8  user-features-online.data
       "redis" is a key-value tool. Use "namespace", not "table".
```

Changes take effect after a restart.

### 9.2 Related commands

| Command | Purpose |
|---|---|
| `polyidus graph` | Draw the map, or what leads to one model with `--system`. `--output FILE` saves it |
| `polyidus trace SYSTEM FEATURE` | Show the path tracing would follow, without reading data. `--details` shows evidence and gaps; `--output FILE` saves a diagram |
| `polyidus doctor` | Test real connections, permissions, tables, and columns |

A JSON Schema will be generated from the same models that load the files. Editors
can use it for autocomplete. It cannot check names across files, so `validate`
is still needed.

### 9.3 Versions

- Adding an optional field keeps `version: 1`.
- Renaming, removing, or changing the meaning of a field needs a new version and
  a command that converts old files.
- The version belongs to each file, so teams can upgrade separately.

## 10. Complete example

A card-fraud model uses `avg_amount_30d`, calculated daily, and `txn_count_1h`,
calculated from a stream. It shows the finished format; none of its connectors are
built yet.

```
payments-service ─► transactions ─► cdc ─► txn-events ─┬─► stream-features ─► user-features-online
                                                       └─► land-events ─► raw-transactions ─┐
                                                                                            ▼
                                                       exchange-rates (vendor) ─► convert-currency
                                                                                            ▼
user-features-online ◄─ materialize ◄─ user-features-offline ◄─ build-features ◄─ clean-transactions
```

```yaml
# file: polyidus.yaml
version: 1
database: polyidus.db

paths:
  connections: connections.yaml
  pipelines:   [pipelines/]
  systems:     [systems/]

submitters:
  fraud-drift-job:
    token: "env:POLYIDUS_FRAUD_TOKEN"
    systems: [fraud]
```

```yaml
# file: connections.yaml
version: 1
connections:
  payments-db:
    tool: postgres
    host: payments-db.internal
    database: payments
    auth: { method: password, user: polyidus_ro, secret: "file:/secrets/payments-db" }
    allow:
      - public.transactions.amount
      - public.transactions.currency
      - public.transactions.created_at
  warehouse:
    tool: postgres
    host: warehouse.internal
    database: analytics
    auth: { method: password, user: polyidus_ro, secret: "file:/secrets/warehouse" }
    allow:
      - raw.transactions.amount
      - raw.transactions.currency
      - raw.transactions.created_at
      - "raw.exchange_rates.*"
      - clean.transactions.amount_usd
      - clean.transactions.created_at
      - "features.*"
  kafka:
    tool: kafka
    host: kafka.internal:9092
    auth: { method: password, user: polyidus_ro, secret: "env:KAFKA_PASSWORD" }
    allow: [payments.transactions]
  redis:
    tool: redis
    host: redis.internal:6379
    auth: { method: password, user: polyidus_ro, secret: "env:REDIS_PASSWORD" }
    allow: ["user_features:"]
  airflow:
    tool: airflow
    url: https://airflow.internal
    auth: { method: password, user: polyidus_ro, secret: "env:AIRFLOW_PASSWORD" }
    allow: [land_events, convert_currency, build_features, materialize]
    allow_logs: [build_features]
  github:
    tool: github
    auth: { method: token, secret: "env:GITHUB_TOKEN" }
    allow: [acme/payments, acme/pipelines, acme/features]
  loki:
    tool: loki
    url: https://loki.internal
    auth: { method: token, secret: "env:LOKI_TOKEN" }
    allow:
      - { app: payments }
      - { app: debezium }
      - { app: convert-currency }
      - { app: stream-features }
  slack:
    tool: slack
    auth: { method: token, secret: "env:SLACK_TOKEN" }
    allow: ["#fraud-alerts"]
```

```yaml
# file: pipelines/payments/ingestion.yaml
version: 1
datasets:
  transactions:
    owner: payments-team
    description: One row per card payment, in the customer's local currency.
    data: { connection: payments-db, table: public.transactions, time_column: created_at }
    changes:
      - { connection: github, repo: acme/payments, path: migrations/, environment: production }
  txn-events:
    data: { connection: kafka, topic: payments.transactions }
  raw-transactions:
    data: { connection: warehouse, table: raw.transactions, time_column: created_at }

processes:
  payments-service:
    owner: payments-team
    writes: [transactions]
    changes:
      - { connection: github, repo: acme/payments, path: src/, environment: production }
    logs:
      - { connection: loki, labels: { app: payments } }
  cdc:
    owner: data-platform
    reads:  [transactions]
    writes: [txn-events]
    logs:
      - { connection: loki, labels: { app: debezium } }
  land-events:
    owner: data-platform
    reads:  [txn-events]
    writes: [raw-transactions]
    runs:
      - { connection: airflow, job: land_events }
```

```yaml
# file: pipelines/payments/currency.yaml
version: 1
datasets:
  exchange-rates:
    external: true
    owner: fx-vendor
    description: Value of one unit of each currency in US dollars, one row per day.
    data: { connection: warehouse, table: raw.exchange_rates, time_column: rate_date }
  clean-transactions:
    description: Card payments with the amount converted to US dollars.
    data: { connection: warehouse, table: clean.transactions, time_column: created_at }

processes:
  convert-currency:
    owner: data-platform
    reads:  [raw-transactions, exchange-rates]
    writes: [clean-transactions]
    runs:
      - { connection: airflow, job: convert_currency }
    changes:
      - { connection: github, repo: acme/pipelines, path: convert/ }
    logs:
      - { connection: loki, labels: { app: convert-currency } }
    derives:
      clean-transactions.amount_usd:
        - raw-transactions.amount
        - raw-transactions.currency
        - exchange-rates.currency
        - exchange-rates.rate
```

```yaml
# file: pipelines/features/user-features.yaml
version: 1
datasets:
  user-features-offline:
    owner: ml-team
    data: { connection: warehouse, table: features.user, time_column: feature_date }
  user-features-online:
    owner: ml-team
    data: { connection: redis, namespace: "user_features:" }

processes:
  build-features:
    owner: ml-team
    reads:  [clean-transactions]
    writes: [user-features-offline]
    covers: { clean-transactions: 30d }
    runs:
      - { connection: airflow, job: build_features }
    changes:
      - { connection: github, repo: acme/features, path: batch/ }
    logs:
      - { connection: airflow, job: build_features }
    derives:
      user-features-offline.avg_amount_30d: [clean-transactions.amount_usd]
  materialize:
    owner: ml-team
    reads:  [user-features-offline]
    writes: [user-features-online]
    runs:
      - { connection: airflow, job: materialize }
    derives:
      user-features-online.avg_amount_30d: [user-features-offline.avg_amount_30d]
  stream-features:
    owner: ml-team
    reads:  [txn-events]
    writes: [user-features-online]
    covers: { txn-events: 1h }
    changes:
      - { connection: github, repo: acme/features, path: stream/ }
    logs:
      - { connection: loki, labels: { app: stream-features } }
    derives:
      user-features-online.txn_count_1h: [txn-events.user_id]
```

```yaml
# file: systems/fraud.yaml
version: 1
systems:
  fraud:
    notify:
      - { connection: slack, channel: "#fraud-alerts" }
    features:
      - from: user-features-offline
        columns: [avg_amount_30d]
        rename: { avg_amt: avg_amount_30d }
      - from: user-features-online
        columns: [txn_count_1h]
```

### How it is used

The vendor's file loses its Japanese yen rows on December 18.
`convert-currency` falls back to a rate of 1.0, so 8,000 yen becomes 8,000
dollars. On December 24, `avg_amt` drifts.

| Step | Polyidus checks | Finds |
|---|---|---|
| 1 | `rename` | `avg_amt` is `user-features-offline.avg_amount_30d` |
| 2 | `user-features-offline` | The average rose |
| 3 | `covers` on `build-features` | Must search 30 days of `clean-transactions` |
| 4 | `clean-transactions.amount_usd` | Jumped on December 18 |
| 5 | `raw-transactions` | Normal |
| 6 | `exchange-rates` | No yen rows since December 18 |
| 7 | `convert-currency` runs and changes | All succeeded; nothing changed |
| 8 | `convert-currency` logs | "rate missing, using 1.0", first seen December 18 |

The cause lies between the last place the problem is visible and the first place
it is not. Here that is `convert-currency`, triggered by the vendor's file.

## 11. Limits

**Known limits**

- The map contains only what people wrote. An undeclared job is invisible.
- `derives` has no shortcut for a job that copies hundreds of columns.
- Two paths that calculate the same feature cannot be marked "these should
  match". An optional field can be added later.
- The health of stream processors, such as restarts and delay, cannot be checked.
  A stalled one shows only in its logs, or as data that stops arriving. A new kind
  of evidence can be added after v1.
- Changes that nobody recorded are invisible, including most vendor changes. Only
  their effect on the data can be seen.
- Hidden log values can include useful ones, such as which currency was missing.
- Column limits cover tables only. Files, streams, key-value stores, and documents
  are allowed as a whole, so limit private fields in the tool itself.
- One invalid file stops a restart for every team. Run `validate` before merging.

**Settled outside this format**

- **How far back to look for changes.** Polyidus starts 7 days before the period
  being checked, after `covers` is applied. There is no setting, because the map
  does not say how to investigate.
- **How connector programs are run.** Decided when connectors are built. A setting
  can be added as an optional field.
