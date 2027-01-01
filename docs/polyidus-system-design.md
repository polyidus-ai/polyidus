# Polyidus v1: System Design

**Status:** agreed in outline on 2027-01-01. The trigger and its storage are
built (section 5). The rest is not. Section 17 lists the open questions.

---

## 1. What v1 does

A drift job reports that a feature of an ML system has drifted. Polyidus finds
the likely cause by reading **metadata** about the pipeline, and sends a report to
Slack or email.

**Goals**

1. Name the likely cause, with cited evidence, and list what could not be checked.
2. Work with any infrastructure. New tools need an adapter, not agent changes.
3. Never open the data itself, and never change the user's systems.
4. Never silently lose an accepted alert.

**Not in v1:** detecting drift, fixing anything, other kinds of ML incidents,
interactive questions, and reading tables, files, or streams.

### Terms

| Term | Meaning |
|---|---|
| **Metadata** | Facts about data, such as its columns, checks, and statistics, but not the rows |
| **Dataset** | Any stored data: a table, a file, or a stream |
| **Job** | A program that reads datasets and writes others |
| **Lineage** | Which datasets and jobs each dataset was made from |
| **OpenLineage** | A standard format in which jobs report each run, with what they read and wrote |
| **Facet** | A block of extra facts in an OpenLineage report, such as the column list |
| **Lineage store** | A server that saves these reports and answers questions about them, such as Marquez |
| **Service catalog** | A directory of systems, owners, and links, such as Backstage |
| **Identity provider (IdP)** | A service that issues signed tokens proving who someone is |
| **Vault** | A locked store for secrets. It can also create logins that expire |
| **Service account** | An identity for a program instead of a person |
| **MCP** | A standard way for an AI agent to call tools on another server |

## 2. Decisions

| # | Decision | Reason | Cost |
|---|---|---|---|
| D1 | OpenLineage describes the pipeline. There are no system config files | Nobody has to write or update a map by hand | Teams without OpenLineage must set it up first |
| D2 | Read metadata only, never tables | Much safer, and easier for a security team to approve | A shift can be missed when a job reports no statistics |
| D3 | Use column statistics when jobs report them, and name the datasets that lack them | They show a shift without opening a table | Few jobs may report them at first |
| D4 | One settings file, with the list of allowed sources | References in metadata cannot be trusted | One file to maintain |
| D5 | The service catalog, Vault, Kubernetes, and the IdP are optional | Requiring them would exclude many teams | Two versions of each part to test |
| D6 | The trigger saves the alert first. A separate step looks things up | An outage elsewhere cannot lose an alert | One more step |
| D7 | The agent reaches infrastructure only through a separate MCP server | The agent never holds a login | One more process to run |
| D8 | Each investigation has its own short-lived token (token 2) | A mistake or an attack is limited to one incident | Polyidus must manage a signing key |
| D9 | Code chooses the next step, and the model interprets evidence | Runs are repeatable and can be tested | Less freedom for unusual cases |
| D10 | The model sees commit details, never code | Code can contain secrets | The report can name a commit, but not say what its code did |

## 3. The whole system

```mermaid
flowchart TB
    J[Drift job] -->|alert + token 1| T

    subgraph P["Polyidus service"]
        T[Trigger] --> DB[(Database)]
        DB --> R[Preparer]
        R -->|map + token 2| A[Agent]
        A --> V[Verifier]
        V --> N[Notifier]
    end

    R --> L[(Lineage store)]
    R -.-> C[(Service catalog)]
    A <--> M[LLM]
    A -->|question + token 2| S[MCP server]
    S -->|log in| K[Vault or secret file]
    S --> L
    S --> G[GitHub]
    S --> O[Log store]
    N --> OUT[Slack or email]
```

| Part | Job | Must never |
|---|---|---|
| **Trigger** | Check the sender, save the alert, open an incident | Call other systems |
| **Preparer** | Get the lineage and owner, build the map, create token 2 | Decide on a cause |
| **Agent** | Go up the lineage and find the likely cause | Hold a login, or know an address |
| **MCP server** | Check token 2, log in, run fixed questions, return summaries | Trust a question because the agent asked it |
| **Verifier** | Check each claim against its evidence, set the confidence | Add new claims |
| **Notifier** | Send the saved report | Be callable by the agent |

The service and the MCP server are **separate processes**, even on one laptop.
Only the MCP server can use the logins for evidence sources. The service has its
own logins for the lineage store, the catalog, the LLM, and Slack or email. The
code that uses them never passes them to the model.

## 4. The example used below

The `fraud` system uses the feature `avg_amt`, the average payment in 30 days. The full
pipeline is in `tests/unit/core/test_trace.py`.

```
fraud
└─ user-features-offline            layer 1   made by  build-features
   └─ clean-transactions            layer 2   made by  convert-currency
      ├─ raw-transactions           layer 3   made by  land-events
      └─ exchange-rates             layer 3   from a vendor
```

**What really happened:** on 10 January, a commit to `convert-currency` stopped it
from converting amounts to US dollars. On 12 January, the drift job reports that
`avg_amt` has drifted.

## 5. Trigger (built)

### 5.1 The alert

The drift job sends every run, including healthy ones, to `POST /v1/drift-runs`.
Healthy runs show when drift began and when it ended.

```json
{
  "schema_version": "1",
  "run_id": "fraud-drift-2027-01-12",
  "system": "fraud",
  "tool": "custom",
  "finished_at": "2027-01-12T02:04:00Z",
  "current":   { "start": "2027-01-05T00:00:00Z", "end": "2027-01-12T00:00:00Z" },
  "reference": { "start": "2026-12-08T00:00:00Z", "end": "2027-01-05T00:00:00Z" },
  "result": { "features": [ { "feature": "avg_amt", "drifted": true } ] }
}
```

- `tool` is `evidently` or `custom`, and selects the parser. Evidently's JSON is
  sent unchanged, needs `include_tests=True`, and must come with `tool_version`.
- The tool decides what has drifted. Polyidus does not recalculate it.
- All times need a UTC offset.
- `report_url` is optional. It is shown in the report but never opened.

A new tool needs one `Tool` value, one parser, and one line in `PARSERS`.

### 5.2 Who sent it

Two separate questions are asked:

1. **Who are you?** Token 1 answers this.
2. **May you speak for this system?** The settings list which systems each sender
   may report on. The name inside the alert is only a claim.

| Token 1 | How it is checked | Status |
|---|---|---|
| Secret token | Compared with the one in a file or environment variable | Built |
| IdP token | Signature, issuer, audience (that it was made for Polyidus), and expiry | Later |

### 5.3 What happens to it

In one database transaction:

1. An exact retry gets the original answer.
2. A run about older data than one already saved is stored as `outdated`.
3. Each drifted or missing feature is linked to its open incident, if it has one.
4. All the others go into **one** new incident.
5. A healthy feature with an open incident is marked as recovered. The incident
   closes when all its features have recovered.

| Result | No open incident | Open incident |
|---|---|---|
| `drifted`, `missing` | New incident | Linked |
| `ok` | Nothing | Recovered |
| `warning`, `unknown` | Nothing | Unchanged |

The run's `decision` is `outdated`, `investigating`, `attached`, `undetermined`, or
`no_drift`. An incident stays open after its report, so continuing drift does not
cause a second report.

| Code | Meaning |
|---|---|
| `202` | Saved |
| `200` | Already saved; the original answer |
| `401` / `403` | Unknown token / system unknown or not allowed for this token |
| `413` / `422` | Over 1 MB / invalid, with the field named |
| `503` | Not saved; try again |

The same `run_id` with different content is saved as a new revision. The trigger
assumes one drift job per system. A rate limit (`429`) is not built yet.

**In the example:** the alert is saved, `avg_amt` has no open incident, and incident
42 is opened. The drift job is done.

### 5.4 Missing features

Each run is compared with the system's previous accepted run. A feature that was
there and is now gone is `missing`, and stays missing until it is reported again.
Outdated runs are not used for the comparison.

Two limits follow. A feature absent from the very first run goes unnoticed. A
feature that is **removed on purpose** opens an incident that stays open, because
Polyidus cannot tell the difference. Closing one by hand is not built yet.

## 6. Preparer

A background worker picks up incident 42. If it stops halfway, another attempt
continues. After three failed attempts, a failure notice is sent.

### 6.1 Finding the start

The ML system appears in OpenLineage as a **job with the same name**, `fraud`, whose
inputs are its feature datasets. The preparer looks for the drifted feature among
their columns.

If the drift tool uses another name, a custom facet on that job translates it.
Here, `avg_amt` is the column `avg_amount_30d` in `user-features-offline`. If
several inputs have the column, all of them are starting points.

If the feature cannot be found, the report says so, instead of guessing.

### 6.2 Building the map

The preparer asks the lineage store for everything upstream of the start, and
converts it to the existing `SystemMap`. `graph` and `trace` use the same map.

- Column lineage is used where it exists. Otherwise, all columns of an input count.
- The map is limited to 50 datasets. A larger one is cut, and the
  report says so.
- Hosts and full table names are replaced with short names. The agent sees only
  those.
- A dataset that no job writes is either an outside source or a **gap**, where a job
  does not report to OpenLineage. The report lists it, because we cannot tell
  which it is.

A job that cannot send reports can be described once by hand: OpenLineage accepts
job and dataset descriptions that do not belong to a run.

### 6.3 Owner

The owner comes from the service catalog if there is one, and otherwise from the
ownership facet. If neither has it, the report goes to the default channel.

### 6.4 Token 2

```json
{
  "iss": "polyidus",
  "aud": "polyidus-mcp",
  "exp": 1799720400,
  "incident": 42,
  "system": "fraud",
  "may_read": ["user-features-offline", "build-features",
               "clean-transactions", "convert-currency",
               "raw-transactions", "land-events", "exchange-rates"],
  "changes_since": "2026-12-29T00:00:00Z"
}
```

- **Polyidus signs it** with a private key. The MCP server has only the public key:
  it can check tokens, but not create them.
- **It lasts 15 minutes** and is created when the investigation starts, so it does
  not expire while waiting.
- **It is passed as LangGraph runtime context.** This gives values to the agent's code
  without putting them in the graph's state. The state is saved and may reach the
  model; the token must do neither. It is never logged.
- **`changes_since`** is 7 days before the period being checked, because a cause often
  comes before its effect.

## 7. Agent

The agent is a LangGraph graph, which means a set of steps with rules for moving
between them.

```
collect ──► assess ──► suspect confirmed, or nothing left? ──► conclude ──► verify
   ▲                              │ no
   └──────── next layer ◄─────────┘
```

| Step | Done by | What happens |
|---|---|---|
| **Collect** | Code | Ask the same questions about every dataset and job in this layer, in parallel |
| **Assess** | Code, then the model | Code gives each one a status. The model explains the evidence and ranks the possible causes |
| **Next layer** | Code | Choose which branches to follow |
| **Conclude** | Model | Write the claims, each with evidence IDs |

### 7.1 The status of a dataset or job

| Status | When |
|---|---|
| **Problem found** | A failed check, a schema change, a shift in statistics, a failed or missing run, or a new code version |
| **No known problem** | Everything we could see looks fine |
| **Unknown** | There is no metadata, or it could not be read |

**"No known problem" is not "normal".** A check asks whether data broke a rule, not
whether it changed. If the rule is "between 0 and 10,000", an average that falls
from 84 to 61 passes. Only statistics can show that a dataset is **normal**.

### 7.2 When to stop

> Stop when a dataset or its job has a problem that could explain the drift, **every
> input was checked and has no known problem**, and the problem started before the
> drift.

The agent therefore always looks one layer above the suspect. Otherwise, it could
blame a commit that happened at the same time as a problem further up.

- A branch is skipped only if statistics show that it is normal.
- `Unknown` never counts as healthy. The agent may go past it, but the gap lowers the
  confidence and is listed in the report.
- The agent also stops at the end of the lineage, or when its budget runs out.

**Budget for one incident:** 60 tool calls, 10 model turns, 100,000 tokens, and 5
minutes. These are starting values.

### 7.3 In the example

| Layer | Checked | Result |
|---|---|---|
| 1 | `user-features-offline`, `build-features` | No known problem: checks pass, same schema, same code version |
| 2 | `clean-transactions` | No known problem: all checks pass |
| 2 | `convert-currency` | **Problem found:** code version changed from `a1f3` to `b7c9` on 10 January |
| 3 | `raw-transactions`, `land-events`, `exchange-rates` | No known problem |

The agent stops. `convert-currency` changed before the drift was reported, and its
inputs have no known problem.

If `clean-transactions` also reported statistics, they would show that the average
of `amount_usd` fell while the inputs stayed normal. That would raise the
confidence from medium to high.

## 8. MCP server

### 8.1 What can be asked

| Tool | Answers | Source |
|---|---|---|
| `get_schema_changes` | Columns added, removed, or given a new type | OpenLineage |
| `get_checks` | Each check: column, pass or fail, expected and actual value | OpenLineage |
| `get_statistics` | Rows, nulls, distinct values, min, max, and quantiles, now and before | OpenLineage |
| `get_runs` | Start, end, state, and a cleaned error message | OpenLineage |
| `get_changes` | Code versions, then the commits between them: ID, time, title, file names | OpenLineage, GitHub |
| `get_log_patterns` | New or much more frequent messages, with values hidden | Log store |

Each tool takes the short name of a dataset or job. The agent cannot write a
query, or choose an address.

### 8.2 Answering one question

The agent asks `get_changes("convert-currency")`.

| # | Step | In the example | If it fails |
|---|---|---|---|
| 1 | Check token 2: signature, audience, expiry | Valid | `denied` |
| 2 | Check that the name is in `may_read` | It is | `denied` |
| 3 | Read its metadata from the lineage store | Versions `a1f3` and `b7c9`, repository `acme/pipelines` | `unavailable` |
| 4 | Check the reference against the allowed sources | `acme/*` is allowed | `denied` |
| 5 | Get a login | A read-only GitHub token | `unavailable` |
| 6 | Ask a fixed question, with a time limit | Commits between the two versions | `unavailable` |
| 7 | Clean and shorten the answer | One commit | Cut, and marked as cut |
| 8 | Write the audit log, then answer | | The question fails |

Every answer has a status:

| Status | Meaning | Supports "nothing changed"? |
|---|---|---|
| `ok` | Answered | Yes |
| `empty` | Looked, and found nothing | Yes |
| `denied` | Refused by our rules or by the source | No |
| `unavailable` | Timeout, outage, or bad answer | No |
| `unsupported` | Nobody reports this | No |

The agent's **code**, not the model, saves each answer as evidence and gives it an ID
such as `E7`.

### 8.3 Getting a login

Logins come only from the settings file. A secret path found in metadata is never
followed.

| Setup | How |
|---|---|
| **Simple** | An environment variable or a file |
| **Kubernetes and Vault** | The server proves its service account to Vault, which gives it a Vault token. It then reads the secret or asks for a temporary login |

Vault cannot create temporary logins for every tool. For the others, it stores a
normal read-only token. Each source has its own Vault role, so a mistake with one
does not open the rest.

Token 2 is never passed on to GitHub or any other source. The MCP specification
forbids it, and requires a server to reject tokens made for someone else.

### 8.4 Cleaning

All text from outside is **data, never instructions**. Before it reaches the model,
the server limits its size to 16 KB, removes control characters, and hides values
that look like emails, phone numbers, card numbers, or secrets. Raw log lines,
code, and the names of commit authors are never returned.

## 9. Verifier and confidence

1. **Code** checks that every claim cites existing evidence, that "nothing changed"
   is backed by `ok` or `empty`, and that no cause starts after its effect.
2. **A separate model call** checks whether the evidence supports each claim. It does
   not see the agent's reasoning.
3. Unsupported claims are removed. If none remain, the agent gets one more try.

Confidence comes from rules, not from the model:

| Confidence | Rule |
|---|---|
| **High** | Statistics show normal inputs and a shifted output, and a fitting change or failure lies between them |
| **Medium** | A fitting problem was found and no input has a known problem, but statistics are missing |
| **Low** | Anything weaker, such as an unchecked input |

| Verdict | Meaning |
|---|---|
| `pipeline_fault` | A job, schema, or run in the pipeline explains the drift |
| `source_change` | The problem was already present in an outside source |
| `no_fault_found` | Everything was checked and nothing was wrong. Behavior may really have changed |
| `inconclusive` | Too much could not be checked |

## 10. Report

```
[fraud] Likely pipeline fault: medium confidence

avg_amt probably drifted because of a change to convert-currency.
  • Its code version changed on 10 January, before the drift [E5]
  • Commit b7c9: "Simplify amount handling" in convert/amounts.py [E6]
  • Its inputs have no known problem [E8, E9, E10]

Could not confirm: clean-transactions reports no column statistics.
Next: ask data-platform to review commit b7c9.
```

The report is saved before it is sent, and sending is retried for up to 24 hours. In
rare cases it can arrive twice, which is better than not at all. A channel found in
the catalog is used only if the settings allow it.

## 11. Where facts come from

| Fact | Where it is stored |
|---|---|
| Datasets, jobs, and how they connect | OpenLineage |
| Columns and types | `schema` facet |
| Which column came from which | `columnLineage` facet |
| Validation results | `dataQualityAssertions` facet |
| Column statistics | `dataQualityMetrics` facet |
| Deployed code version and repository | `sourceCodeLocation` facet |
| Run failures | `errorMessage` facet |
| Owner | `ownership` facet, or the catalog |
| Log location, feature names, and channel | Custom facet, or catalog annotations |

**OpenLineage holds what happened; the catalog holds where things are.** With a
catalog, each entry needs the dataset's OpenLineage name, so both are known to be
the same thing:

```yaml
kind: Resource
metadata:
  name: clean-transactions
  annotations:
    polyidus/lineage-name: postgres://warehouse/clean.transactions
spec:
  type: dataset
  owner: data-platform
```

OpenLineage defines how to send reports, but not how to read them. Each lineage
store therefore needs its own adapter. Marquez is the first.

**`polyidus coverage`** shows what a system's metadata is
missing, such as "3 of 5 datasets have no statistics".

## 12. Settings

One file describes Polyidus, not the pipeline. It holds references to secrets,
never the secrets. The exact format is.

```yaml
database: polyidus.db

submitters:
  fraud-drift-job:
    token: "env:FRAUD_DRIFT_TOKEN"
    systems: [fraud]

lineage:
  tool: marquez
  url: https://marquez.internal

catalog:                              # optional
  tool: backstage
  url: https://backstage.internal

sources:                              # the only places Polyidus may look
  github:
    allow: ["acme/*"]
    auth: { method: token, secret: "file:/secrets/github" }
  loki:
    url: https://loki.internal
    auth: { method: token, secret: "file:/secrets/loki" }

notify:
  slack:
    secret: "env:SLACK_TOKEN"
    channels: ["#fraud-alerts", "#ml-alerts"]
    default: "#ml-alerts"
```

An error in this file stops Polyidus from starting.

## 13. Security

| Threat | Protection |
|---|---|
| A stolen token 1 | Limited to its systems. It gives no read access, but can cause false incidents |
| A stolen token 2 | Limited to one incident and 15 minutes, and accepted only by the MCP server |
| Hidden instructions in a commit title, log, or check name | Treated as data. The agent has no tool for writing or sending, and the MCP server checks every question |
| A fake lineage report adds another team's data | Only its metadata could be read, and only from allowed sources. It can still mislead a report, so **the lineage store must require a login to write** |
| A reference to a harmful address | Only allowed sources are contacted, and redirects are not followed |
| The MCP server is taken over | It holds only read-only logins to metadata, never to data. This is still the most valuable target |
| Sensitive text reaching the LLM provider | No rows, code, or raw logs. Min, max, and check values can still reveal single values, so they are hidden for text columns |

Marquez's API description defines no login. Put it behind a proxy that requires one.

**These protections reduce the effect of hidden instructions but cannot remove it.**
They could still change what a report says.

## 14. Failures

| What fails | What happens |
|---|---|
| Lineage store, before the map is built | Retry, then send a notice that the cause could not be investigated |
| Service catalog | Continue with the ownership facet and the default channel |
| One source, or Vault | Mark as `unavailable`, continue, and list it in the report |
| The LLM | Retry, then send the evidence without a conclusion |
| Budget or token 2 runs out | Report what was found so far |
| Polyidus stops during an investigation | Another attempt continues from the saved evidence, with a new token 2 |
| Slack or email | Retry for 24 hours |
| Polyidus is down when an alert is sent | The drift job retries, then the alert is lost unless it is sent again. Monitor `/healthz` |

## 15. Code and storage

```
src/polyidus/
  core/         drift, incident, map, trace, evidence, report     partly built
  triggers/     the alert endpoint                                 built
  store/        SQLite                                             built
  settings.py   reads the settings file                            partly built
  lineage/      adapters for lineage stores, builds the map        new
  service_catalog/  adapters for service catalogs                  new
  agents/       preparer, graph, verifier, prompts/                new
  mcp_server/   tools, token check, logins, sources/               new
  safety/       allowed sources, cleaning text from outside         new
  notify/       Slack and email                                    new
```

**Rules**

- `core/` imports nothing else from Polyidus.
- `agents/` never imports `mcp_server/`. They talk only through MCP.
- `mcp_server/` never imports `agents/`, `triggers/`, or `store/`.
- Prompts are versioned files, not text inside code.
- Folders are created when their first real code is written.

**What is left of the config files.** They were removed on 2027-01-01, with the
commands `validate`, `graph`, and `trace`. The map and the code behind `graph` and
`trace` stay. The commands return when OpenLineage can fill the map. `settings.py`
reads the parts of the settings that the trigger needs: `database` and `submitters`.

**Tables**

| Table | One row for each | Status |
|---|---|---|
| `drift_runs`, `drift_run_features` | Accepted alert, and each feature in it | Built |
| `incidents`, `incident_features` | Incident, and each feature in it | Built |
| `evidence` | Answer from the MCP server | New |
| `reports`, `deliveries` | Report, and each attempt to send it | New |

The database itself prevents two open incidents for the same feature. Records are
kept for 90 days by default. The MCP server keeps its own audit log.

## 16. Build order and tests

| Stage | Build | Done when |
|---|---|---|
| 1. **Lineage test** | Marquez on a laptop, with reports for the fraud pipeline | We can build the same map as the one in `tests/unit/core/test_trace.py` |
| 2. Settings and map | The rest of the settings, the Marquez adapter, `coverage` | `trace` and `graph` work from OpenLineage |
| 3. MCP server | Token 2, and the four tools that need only OpenLineage | Questions outside the incident are refused |
| 4. Agent | Preparer, graph, verifier, Slack | The fraud example gives the right report |
| 5. More sources | GitHub and logs | The report names the commit |
| 6. Larger companies | IdP, Vault, and service catalog | The same incident gives the same report with either setup |

**Stage 1 decides whether the design works.** If Marquez does not return the facts in
section 11, we revise the design. Streamly, our test
system, does not send OpenLineage reports yet. It must before we can test a real
pipeline.

**Tests**

| Kind | Covers |
|---|---|
| Unit | Parsers, incident rules, map building, status, stop rule, confidence |
| Security | Names outside the scope, expired or wrong tokens, sources that are not allowed, hidden instructions, secrets in logs |
| Recorded answers | Each adapter, without a live system |
| Agent | The right conclusion from saved evidence, run on every prompt change |
| End to end | Cause a real fault, send an alert, and check the report |

The end-to-end tests include cases with no fault. Otherwise, an agent that always
blames the pipeline would score well.

**Targets:** the right cause is first in 70% of incidents and in the top three in 90%,
confidently wrong in at most 5%, and a median time under 5 minutes.

## 17. Open questions

**To find out in the lineage test**

1. Does Marquez return every facet we need, including old values to compare with?
2. Which common tools really report column lineage, statistics, and code versions?
3. Does the current Great Expectations version still work with OpenLineage?

**Later**

4. Which LLM providers must v1 support? Some teams will not allow an outside one.
5. Do we need more than one drift job per system?
6. Should reading tables return as an option, to confirm a shift?
