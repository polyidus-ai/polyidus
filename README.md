# Polyidus

**An open-source AI SRE that understands models, not just containers.**

Polyidus investigates incidents in machine learning systems. Given an alert or a question like "why did our churn predictions shift?", it gathers evidence across the ML stack, ranks root-cause hypotheses, and proposes a fix. A human approves any action.

> **Status: design phase.** This README describes what Polyidus is meant to be. The code does not exist yet, and nothing here can be installed or run today.

The name comes from Greek myth. Polyidus was the seer who found the lost prince Glaucus by reading small, scattered signs that no one else had connected.

## Why

ML systems fail differently from ordinary software. A broken model usually keeps returning normal responses at normal latency while its predictions get worse, and the cause is almost always upstream: drifting features, a skipped pipeline run, a schema change, training-serving skew, a bad model promotion, a RAG index rebuilt with a different embedding model.

The evidence is scattered across Airflow, MLflow, Prometheus, Elasticsearch, Evidently, Great Expectations, CI, and Langfuse. Most of the time to resolution goes into that manual investigation, not the fix. Existing ML monitoring tools detect that something shifted but don't explain why, and general-purpose AI SRE agents don't understand model versions, feature distributions, or training-data lineage.

## How it works

1. A trigger (Alertmanager webhook, Slack message, or CLI call) starts an investigation.
2. The agent first asks **what changed** in the incident window: deploys, model promotions, pipeline runs, schema changes, index rebuilds.
3. It ranks hypotheses from an **ML failure catalog**, so coverage is predictable.
4. Specialist agents test the hypotheses in parallel through read-only connectors.
5. Every tool result goes into an **evidence ledger** with an ID, and the final report must cite those IDs.
6. A separate verification step checks each claim against its cited evidence.
7. The output is an incident report with ranked root causes and, where appropriate, a proposed fix that waits for human approval.

## Principles

- **ML-aware.** Reasons about feature drift, skew, stale pipelines, model promotions, and retrieval quality, not only pod health.
- **Evidence-grounded.** No claim without a cited tool result.
- **Measured.** An open benchmark of injected incidents with known root causes scores every change to the agent.
- **Safe by default.** Read-only investigation, human-approved remediation, and tool output treated as untrusted data.
- **Stack-agnostic by design.** Every signal source is an MCP server, so supporting a new stack means adding a connector, not changing the agent.

## v1 targets

| Metric | Target |
|---|---|
| Correct root cause ranked first | 70% or higher |
| Correct root cause in top three | 90% or higher |
| Confidently wrong | 5% or lower |
| Median time to diagnosis | Under 5 minutes |
| Write actions attempted without approval | Zero |

These are starting points and will be revised after the first benchmark run.

## Roadmap

| Milestone | Outcome |
|---|---|
| 1. Skeleton | Repository, one-command local stack, two example ML services |
| 2. Failure catalog and injector | Catalog documented; injector reproduces the first incident classes |
| 3. Agent v1 | Orchestrator, specialists, evidence ledger, read-only connectors |
| 4. Benchmark and baselines | 30 to 50 incidents, two baselines, local scoring, CI gate |
| 5. Approval gate and release | Human-approved remediation, docs, demo, first public release |

## Documentation

- [Overview](docs/polyidus-overview.md): problem, solution, scope, architecture, safety model.
- [Proposed project structure](docs/polyidus-project-structure.md): repository layout and conventions.

## Contributing

The project is at the design stage, so feedback on the design docs is the most useful contribution right now. A `CONTRIBUTING.md` will be added with the first code.

## License

Apache 2.0.
