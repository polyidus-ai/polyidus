"""Step 4: files that do not agree with each other."""

from dataclasses import replace

import pytest
from config_helpers import (
    CONNECTIONS,
    CURRENCY,
    FEATURES,
    FRAUD,
    INGESTION,
    MAIN,
    ConfigFolder,
    error,
    warning,
)

from polyidus.config.problems import Severity, Step
from polyidus.config.tools import TOOLS, matches, matches_start

ASK = "Ask the owner of connections.yaml to add it."
READS = "reads:  [raw-transactions, exchange-rates]"
RATES = "table: raw.exchange_rates, time_column: rate_date"
CONVERT_RUNS = "{ connection: airflow, job: convert_currency }"
CONVERT_LOGS = "{ connection: loki, labels: { app: convert-currency } }"
CLEAN_COLUMNS = "      - clean.transactions.amount_usd\n      - clean.transactions.created_at\n"
OFFLINE = "user-features-offline.avg_amount_30d"

# id: file, old text, new text, text on the expected line, where, message, hint
CASES = {
    # Names
    "X01": (
        CURRENCY,
        READS,
        "reads:  [raw-transactions, exchange-rate]",
        "reads:",
        "convert-currency.reads",
        'Unknown dataset "exchange-rate".',
        'Did you mean "exchange-rates"?',
    ),
    "X02": (
        CURRENCY,
        "writes: [clean-transactions]",
        "writes: [clean-transaction]",
        "writes:",
        "convert-currency.writes",
        'Unknown dataset "clean-transaction".',
        'Did you mean "clean-transactions"?',
    ),
    "X03": (
        FRAUD,
        "from: user-features-online",
        "from: user-features-onlin",
        "from: user-features-onlin",
        "fraud.features.from",
        'Unknown dataset "user-features-onlin".',
        'Did you mean "user-features-online"?',
    ),
    "X04": (
        CURRENCY,
        "{ connection: warehouse, table: clean",
        "{ connection: warehose, table: clean",
        "warehose",
        "clean-transactions.data.connection",
        'Unknown connection "warehose".',
        'Did you mean "warehouse"?',
    ),
    "X07": (
        CURRENCY,
        READS,
        "reads:  [raw-transactions, land-events]",
        "reads:",
        "convert-currency.reads",
        '"land-events" is a process, not a dataset.',
        None,
    ),
    "X08": (
        MAIN,
        "systems: [fraud]",
        "systems: [frau]",
        "[frau]",
        "fraud-drift-job.systems",
        'Unknown system "frau".',
        'Did you mean "fraud"?',
    ),
    # Arrows
    "X10": (
        CURRENCY,
        "writes: [clean-transactions]",
        "writes: [clean-transactions, exchange-rates]",
        "writes:",
        "convert-currency.writes",
        '"exchange-rates" is external, so no process may write to it.',
        'Remove "external: true" if this process creates it.',
    ),
    "X11": (
        FEATURES,
        "covers: { clean-transactions: 30d }",
        "covers: { raw-transactions: 30d }",
        "covers: { raw",
        "build-features.covers.raw-transactions",
        '"raw-transactions" is not in "reads".',
        'Did you mean "clean-transactions"?',
    ),
    "X12": (
        FEATURES,
        "[clean-transactions.amount_usd]",
        "[exchange-rates.rate]",
        "exchange-rates",
        f"build-features.derives.{OFFLINE}",
        '"exchange-rates" is not in "reads".',
        None,
    ),
    "X13": (
        FEATURES,
        f"{OFFLINE}: [clean",
        "txn-events.x: [clean",
        "txn-events.x",
        "build-features.derives.txn-events.x",
        '"txn-events" is not in "writes".',
        None,
    ),
    # Tools and locations
    "X16": (
        CONNECTIONS,
        "tool: kafka",
        "tool: kafak",
        "kafak",
        "kafka.tool",
        'Unknown tool "kafak".',
        'Did you mean "kafka"?',
    ),
    "X17": (
        CONNECTIONS,
        "    database: analytics\n",
        "",
        "  warehouse:",
        "warehouse.database",
        '"postgres" needs "database".',
        None,
    ),
    "X18": (
        CONNECTIONS,
        "    database: analytics\n",
        "    database: analytics\n    url: https://x\n",
        "https://x",
        "warehouse.url",
        '"postgres" has no field "url".',
        "Remove it.",
    ),
    "X19": (
        CONNECTIONS,
        '{ method: password, user: polyidus_ro, secret: "env:REDIS_PASSWORD" }',
        '{ method: github_app, app_id: 1, secret: "env:REDIS_PASSWORD" }',
        "github_app",
        "redis.auth.method",
        '"redis" does not support method "github_app".',
        "Use password.",
    ),
    "X20": (
        FEATURES,
        'namespace: "user_features:"',
        "table: user_features",
        "table: user_features",
        "user-features-online.data.table",
        '"redis" is a key-value tool and has no field "table".',
        'Use "namespace".',
    ),
    "X21": (
        CURRENCY,
        CONVERT_LOGS,
        "{ connection: warehouse, table: clean.logs }",
        "clean.logs",
        "convert-currency.logs",
        '"postgres" cannot be used for "logs".',
        "Use a connection to one of: airflow, loki.",
    ),
    "X22": (
        CURRENCY,
        "{ connection: warehouse, table: raw.exchange_rates, time_column: rate_date }",
        "{ connection: warehouse }",
        "{ connection: warehouse }",
        "exchange-rates.data.table",
        'Missing "table".',
        None,
    ),
    "X23": (
        CURRENCY,
        RATES,
        'table: "raw.*", time_column: rate_date',
        "raw.*",
        "exchange-rates.data.table",
        '"*" can be used only in "allow".',
        "Name one place exactly.",
    ),
    "X25": (
        CONNECTIONS,
        "    database: analytics\n",
        "    database: analytics\n    allow_logs: [x]\n",
        "allow_logs: [x]",
        "warehouse.allow_logs",
        '"allow_logs" is only for job runners.',
        'Use "allow".',
    ),
    "unknown-field-in-runs": (
        CURRENCY,
        CONVERT_RUNS,
        "{ connection: airflow, job: convert_currency, tsk: x }",
        "tsk",
        "convert-currency.runs.tsk",
        '"airflow" is a job runner tool and has no field "tsk" for "runs".',
        'Did you mean "task"?',
    ),
    "S18": (
        CURRENCY,
        "labels: { app: convert-currency }",
        "labels: { app: convert-currency, country: NO }",
        "country",
        "convert-currency.logs.labels.country",
        "This must be text.",
        "Add quotes around the value.",
    ),
    # Access
    "X26": (
        CURRENCY,
        RATES,
        "table: hr.salaries, time_column: rate_date",
        "hr.salaries",
        "exchange-rates.data.table",
        '"warehouse" does not allow table "hr.salaries" in "allow".',
        ASK,
    ),
    "X27": (
        CONNECTIONS,
        CLEAN_COLUMNS,
        "      - clean.transactions\n",
        "      - clean.transactions",
        "warehouse.allow",
        '"clean.transactions" does not say which columns may be read.',
        'Name them, such as clean.transactions.id, or allow all with "clean.transactions.*".',
    ),
    "X28": (
        FEATURES,
        "[clean-transactions.amount_usd]",
        "[clean-transactions.card_number]",
        "card_number",
        f"build-features.derives.{OFFLINE}",
        '"warehouse" does not allow column "card_number" of "clean.transactions".',
        "Ask the owner of connections.yaml to add clean.transactions.card_number.",
    ),
    "X31": (
        CONNECTIONS,
        "    allow_logs: [build_features]\n",
        "",
        None,
        "build-features.logs.job",
        '"airflow" does not allow job "build_features" in "allow_logs".',
        ASK,
    ),
    "X32": (
        CURRENCY,
        "labels: { app: convert-currency }",
        "labels: { app: other }",
        "other",
        "convert-currency.logs.labels",
        '"loki" does not allow these labels in "allow".',
        ASK,
    ),
    "X35": (
        FRAUD,
        '"#fraud-alerts"',
        '"#general"',
        "#general",
        "fraud.notify.channel",
        '"slack" does not allow channel "#general" in "allow".',
        ASK,
    ),
    "text-where-labels-are-needed": (
        CONNECTIONS,
        "      - { app: debezium }",
        "      - { app: debezium }\n      - debezium",
        "      - debezium",
        "loki.allow",
        'Entries for "loki" must be labels, such as { app: payments }.',
        None,
    ),
    # Features
    "X37": (
        FRAUD,
        "{ avg_amt: avg_amount_30d }",
        "{ avg_amt: avg_amount_30 }",
        "rename",
        "fraud.features.rename.avg_amt",
        '"avg_amount_30" is not in "columns".',
        'Did you mean "avg_amount_30d"?',
    ),
}


@pytest.mark.parametrize("case", CASES.values(), ids=CASES.keys())
def test_one_mistake_between_files(fraud, case):
    file, old, new, on_line, where, message, hint = case
    fraud.replace(file, old, new)
    if on_line is None:  # the mistake is in one file, and shows in another
        file, on_line = FEATURES, "job: build_features }\n    derives"
        text = fraud.read(FEATURES)
        line = text[: text.index("    logs:")].count("\n") + 2
    else:
        line = fraud.line(file, on_line)
    assert fraud.new_problems() == [error(file, line, where, message, hint)]
    assert fraud.load().failed_step is Step.CHECK_TOGETHER


# --- Names ---


def test_x05_x06_defined_twice(fraud):
    original = fraud.line(CURRENCY, "  clean-transactions:")
    fraud.write(
        "pipelines/z.yaml",
        """version: 1
datasets:
  clean-transactions: {}
processes:
  exchange-rates: { reads: [txn-events] }
""",
    )
    rates = fraud.line(CURRENCY, "  exchange-rates:")
    errors = [p for p in fraud.new_problems() if p.severity is Severity.ERROR]
    assert errors == [
        error(
            "pipelines/z.yaml",
            line,
            name,
            f'"{name}" is already defined.',
            f"The first one is at {CURRENCY}:{first}.",
        )
        for line, name, first in [(3, "clean-transactions", original), (5, "exchange-rates", rates)]
    ]


def test_x09_two_mistakes_are_sorted_by_file(fraud):
    apply(fraud, "X01")
    fraud.replace(FEATURES, "connection: redis", "connection: rediss")
    assert [(p.file, p.where) for p in fraud.new_problems()] == [
        (FEATURES, "user-features-online.data.connection"),
        (CURRENCY, "convert-currency.reads"),
    ]


def apply(fraud: ConfigFolder, case: str) -> None:
    file, old, new, *_ = CASES[case]
    fraud.replace(file, old, new)


# --- Accepted ---


def test_x14_process_that_updates_its_own_output(fraud):
    fraud.replace(CURRENCY, READS, READS.replace("]", ", clean-transactions]"))
    assert fraud.new_problems() == []


def test_x33_narrower_labels(fraud):
    fraud.replace(INGESTION, "{ app: payments }", "{ app: payments, level: warning }")
    assert fraud.new_problems() == []


# --- Files ---


def with_s3(fraud: ConfigFolder, location: str) -> None:
    fraud.write(
        CONNECTIONS,
        fraud.read(CONNECTIONS)
        + """  lake:
    tool: s3
    bucket: acme
    auth: { method: workload_identity }
    allow: ["events/*"]
""",
    )
    fraud.write(
        "pipelines/lake.yaml",
        f"version: 1\ndatasets:\n  events:\n    external: true\n    data: {location}\n",
    )


def test_files_location(fraud):
    with_s3(fraud, "{ connection: lake, path: events/2026/, format: parquet, time_column: at }")
    assert fraud.new_problems() == []


@pytest.mark.parametrize("path", ["events/../secret", "events/..", "events\\..\\secret"])
def test_x24_path_that_leads_upward(fraud, path):
    with_s3(fraud, f"{{ connection: lake, path: '{path}', format: csv }}")
    [problem] = fraud.new_problems()
    assert problem.message == 'A path must not contain "..".'


def test_unknown_file_format(fraud):
    with_s3(fraud, "{ connection: lake, path: events/, format: xls }")
    [problem] = fraud.new_problems()
    assert problem.where == "events.data.format"
    assert problem.message == "This must be 'parquet', 'csv' or 'json'."


# --- Access ---


def test_x29_time_column_must_be_allowed(fraud):
    fraud.replace(CONNECTIONS, "      - clean.transactions.created_at\n", "")
    assert fraud.new_problems() == [
        error(
            CURRENCY,
            fraud.line(CURRENCY, "table: clean.transactions"),
            "clean-transactions.data.time_column",
            '"warehouse" does not allow column "created_at" of "clean.transactions".',
            "Ask the owner of connections.yaml to add clean.transactions.created_at.",
        )
    ]


def test_x30_without_allow_nothing_can_be_read(fraud):
    text = fraud.read(CONNECTIONS)
    start = text.index("    allow:\n      - raw.transactions.amount")
    fraud.write(CONNECTIONS, text[:start] + text[text.index("  kafka:\n") :])
    problems = fraud.new_problems()
    assert sorted(p.where for p in problems) == [
        "clean-transactions.data.table",
        "exchange-rates.data.table",
        "raw-transactions.data.table",
        "user-features-offline.data.table",
    ]


@pytest.mark.parametrize(
    ("field", "location", "allowed", "missing"),
    [
        (
            "runs",
            "table: ops.job_runs, job: convert_currency",
            ["ops.job_runs.job", "ops.job_runs.status"],
            "started_at, ended_at",
        ),
        (
            "changes",
            "table: ops.changes, subject: x",
            ["ops.changes.subject"],
            "changed_at, summary",
        ),
    ],
    ids=["X34", "X34-changes"],
)
def test_x34_history_tables(fraud, field, location, allowed, missing):
    old = {
        "runs": CONVERT_RUNS,
        "changes": "{ connection: github, repo: acme/pipelines, path: convert/ }",
    }
    fraud.replace(CURRENCY, old[field], f"{{ connection: warehouse, {location} }}")
    entries = "".join(f"      - {a}\n" for a in allowed)
    fraud.replace(CONNECTIONS, CLEAN_COLUMNS, CLEAN_COLUMNS + entries)
    [problem] = fraud.new_problems()
    assert problem.where == f"convert-currency.{field}.table"
    assert problem.message.endswith(f": {missing}.")

    table = allowed[0].rpartition(".")[0]
    fraud.replace(CONNECTIONS, entries, f'      - "{table}.*"\n')
    assert fraud.new_problems() == []


@pytest.mark.parametrize(
    ("pattern", "text", "expected"),
    [
        ("features.*", "features.user.age", True),
        ("features.*", "features", False),
        ("*", "anything", True),
        ("a.*.c", "a.b.c", True),
        ("a.*.c", "a.b.d", False),
        ("clean.transactions.amount", "clean.transactions.amount_usd", False),
        ("a.b", "aXb", False),
        ("[a].?", "a.b", False),
        ("*" * 40 + "x", "y" * 200, False),
    ],
)
def test_matching(pattern, text, expected):
    assert matches(pattern, text) is expected


@pytest.mark.parametrize(
    ("pattern", "start", "expected"),
    [
        ("raw.*", "raw.events.", True),
        ("raw.*.id", "raw.events.", True),
        ("raw.events.id", "raw.events.", True),
        ("raw.event", "raw.events.", False),
        ("clean.*", "raw.events.", False),
    ],
)
def test_matching_a_start(pattern, start, expected):
    assert matches_start(pattern, start) is expected


# --- Features ---


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("[avg_amount_30d]", "[avg_amount_30d, txn_count_1h]"),
        ("{ avg_amt: avg_amount_30d }", "{ txn_count_1h: avg_amount_30d }"),
    ],
    ids=["X36", "X38"],
)
def test_feature_listed_twice(fraud, old, new):
    fraud.replace(FRAUD, old, new)
    [problem] = fraud.new_problems()
    assert problem.message == 'Feature "txn_count_1h" is listed twice.'
    assert problem.line == fraud.line(FRAUD, "columns: [txn_count_1h]")


def test_column_renamed_twice(fraud):
    fraud.replace(FRAUD, "{ avg_amt: avg_amount_30d }", "{ a: avg_amount_30d, b: avg_amount_30d }")
    assert [p.message for p in fraud.new_problems()] == ['"avg_amount_30d" is renamed twice.']


# --- Warnings ---


def test_x40_x41_dataset_that_nothing_writes(fraud):
    fraud.remove_block(INGESTION, "land-events")
    line = fraud.line(INGESTION, "  raw-transactions:")
    assert fraud.new_problems() == [
        warning(
            INGESTION,
            line,
            "raw-transactions",
            "No process writes this, so tracing stops here.",
            'Add the process, or "external: true" if that is intended.',
        )
    ]
    fraud.replace(INGESTION, "  raw-transactions:\n", "  raw-transactions:\n    external: true\n")
    assert fraud.new_problems() == []


def test_x42_box_without_evidence(fraud):
    fraud.replace(
        INGESTION,
        "  txn-events:\n    data: { connection: kafka, topic: payments.transactions }\n",
        "  txn-events: {}\n",
    )
    assert [(p.where, p.message) for p in fraud.new_problems()] == [
        ("txn-events", "This has no evidence, so it cannot be checked.")
    ]


def test_x43_table_without_a_time(fraud):
    fraud.replace(CURRENCY, ", time_column: rate_date", "")
    assert [(p.where, p.message) for p in fraud.new_problems()] == [
        ("exchange-rates.data", 'Without "time_column", this cannot be compared with the past.')
    ]


def test_x45_x47_nobody_is_told(fraud):
    fraud.replace(
        FRAUD,
        '    notify:\n      - { connection: slack, channel: "#fraud-alerts" }\n',
        "",
    )
    assert [(p.severity, p.where) for p in fraud.new_problems()] == [(Severity.WARNING, "fraud")]
    apply(fraud, "X01")
    assert fraud.load().problems[0].severity is Severity.ERROR


def test_x46_login_method_that_is_not_built(fraud, monkeypatch):
    built = replace(TOOLS["loki"], connector_built=True, auth_built=frozenset({"password"}))
    monkeypatch.setitem(TOOLS, "loki", built)
    [problem] = [p for p in fraud.load().problems if p.where.startswith("loki")]
    assert problem.where == "loki.auth"
    assert problem.message == 'Polyidus cannot log in to "loki" with "token" yet.'
