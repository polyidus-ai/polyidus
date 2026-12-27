"""Step 3: each file alone."""

import pytest
from config_helpers import CONNECTIONS, CURRENCY, FEATURES, FRAUD, INGESTION, MAIN, error

from polyidus.config.problems import Step

NOT_A_SECRET = "A secret must be a reference, not the secret itself."
SECRET_HINT = "Use env:NAME, or file: with a full path."
WAREHOUSE_AUTH = 'auth: { method: password, user: polyidus_ro, secret: "file:/secrets/warehouse" }'
CONVERT = "  convert-currency:\n    owner: data-platform\n"

# id: file, old text, new text, text on the expected line, where, message, hint
CASES = {
    "S01": (CURRENCY, "version: 1\n", "", "datasets:", "version", 'Missing "version".', None),
    "S02": (
        CURRENCY,
        "version: 1",
        "version: 2",
        "version",
        "version",
        "Only version 1 is supported.",
        "Write version: 1.",
    ),
    "S05": (
        CURRENCY,
        "processes:\n",
        "connections: {}\nprocesses:\n",
        "connections: {}",
        "connections",
        '"connections" is not allowed in a pipeline file.',
        None,
    ),
    "S06": (
        FRAUD,
        "systems:\n",
        "datasets: {}\nsystems:\n",
        "datasets: {}",
        "datasets",
        '"datasets" is not allowed in a system file.',
        None,
    ),
    "S07": (
        CURRENCY,
        "    logs:",
        "    log:",
        "    log:",
        "convert-currency.log",
        'Unknown field "log".',
        'Did you mean "logs"?',
    ),
    "S08": (
        CURRENCY,
        CONVERT,
        CONVERT + "    zzz: 1\n",
        "zzz",
        "convert-currency.zzz",
        'Unknown field "zzz".',
        None,
    ),
    "S10": (
        CURRENCY,
        "  clean-transactions:\n",
        "  Clean_Transactions:\n",
        "  Clean_Transactions:",
        "Clean_Transactions",
        (
            '"Clean_Transactions" is not a valid name. Use lowercase letters, digits, and '
            "hyphens, starting with a letter."
        ),
        'Try "clean-transactions".',
    ),
    "S11": (
        CURRENCY,
        "  clean-transactions:\n",
        f"  {'a' * 64}:\n",
        "  aaa",
        "a" * 64,
        "A name can have at most 63 characters.",
        None,
    ),
    "S12": (
        FEATURES,
        "covers: { clean-transactions: 30d }",
        "covers: 30d",
        "covers: 30d",
        "build-features.covers",
        "Say which input this covers.",
        "Write { input-name: 30d }.",
    ),
    "S15": (
        CURRENCY,
        "      - { connection: airflow",
        "      { connection: airflow",
        "    runs:",
        "convert-currency.runs",
        "This must be a list.",
        'Start each entry with "- ".',
    ),
    "S16": (
        CURRENCY,
        "    logs:\n      - { connection: loki, labels: { app: convert-currency } }\n",
        "    logs: []\n",
        "    logs:",
        "convert-currency.logs",
        "This must not be empty.",
        "Add an entry, or leave the field out.",
    ),
    "S17": (
        INGESTION,
        "    writes: [transactions]\n",
        "",
        "  payments-service:",
        "payments-service",
        'A process needs "reads", "writes", or both.',
        None,
    ),
    "S20": (
        FEATURES,
        "[clean-transactions.amount_usd]",
        "[amount_usd]",
        "[amount_usd]",
        "build-features.derives.user-features-offline.avg_amount_30d",
        '"amount_usd" does not name a column.',
        "Write it as dataset.column.",
    ),
    "S22": (
        CURRENCY,
        "{ connection: airflow, job: convert_currency }",
        "{ job: convert_currency }",
        "{ job: convert_currency }",
        "convert-currency.runs.connection",
        'Missing "connection".',
        None,
    ),
    "S24": (
        CONNECTIONS,
        '"file:/secrets/warehouse"',
        "hunter2",
        "hunter2",
        "warehouse.auth.secret",
        NOT_A_SECRET,
        SECRET_HINT,
    ),
    "S25": (
        MAIN,
        '"env:POLYIDUS_FRAUD_TOKEN"',
        "hunter2",
        "hunter2",
        "fraud-drift-job.token",
        NOT_A_SECRET,
        SECRET_HINT,
    ),
    "S26": (
        CONNECTIONS,
        '"file:/secrets/warehouse"',
        '"file:secrets/hunter2"',
        "file:secrets",
        "warehouse.auth.secret",
        "The file of a secret must be a full path.",
        SECRET_HINT,
    ),
    "S27": (
        CONNECTIONS,
        WAREHOUSE_AUTH,
        WAREHOUSE_AUTH.replace("method: password, ", ""),
        "/secrets/warehouse",
        "warehouse.auth.method",
        'Missing "method".',
        None,
    ),
    "S28": (
        CONNECTIONS,
        WAREHOUSE_AUTH,
        "auth: { method: password, user: polyidus_ro }",
        "polyidus_ro }",
        "warehouse.auth",
        'Method "password" needs "secret".',
        None,
    ),
    "S29": (
        CONNECTIONS,
        '{ method: token, secret: "env:LOKI_TOKEN" }',
        '{ method: token, user: x, secret: "env:LOKI_TOKEN" }',
        "LOKI_TOKEN",
        "loki.auth.user",
        'Method "token" has no field "user".',
        "Remove it.",
    ),
    "unknown-method": (
        CONNECTIONS,
        '{ method: token, secret: "env:LOKI_TOKEN" }',
        '{ method: tokens, secret: "env:LOKI_TOKEN" }',
        "LOKI_TOKEN",
        "loki.auth.method",
        'Unknown method "tokens".',
        'Did you mean "token"?',
    ),
    "secret-is-a-number": (
        CONNECTIONS,
        '"file:/secrets/warehouse"',
        "12345",
        "12345",
        "warehouse.auth.secret",
        NOT_A_SECRET,
        SECRET_HINT,
    ),
    "box-with-nothing-after-it": (
        INGESTION,
        "  txn-events:\n    data: { connection: kafka, topic: payments.transactions }\n",
        "  txn-events:\n",
        "  txn-events:",
        "txn-events",
        "This must contain fields, such as name: value.",
        "Write {} if there are no details yet.",
    ),
    "field-with-nothing-after-it": (
        CURRENCY,
        "    logs:\n      - { connection: loki, labels: { app: convert-currency } }\n",
        "    logs:\n",
        "    logs:",
        "convert-currency.logs",
        "This has no value.",
        "Add one, or leave the field out.",
    ),
    "owner-is-a-date": (
        CURRENCY,
        "owner: fx-vendor",
        "owner: 2026-12-18",
        "2026-12-18",
        "exchange-rates.owner",
        "This must be text.",
        "Add quotes around the value.",
    ),
    "old-format": (
        MAIN,
        "submitters:",
        "systems:\n  fraud: {}\nsubmitters:",
        "systems:\n".strip(),
        "systems",
        '"systems" is not allowed in the main config.',
        'Put it in a file listed under "paths".',
    ),
}


@pytest.mark.parametrize("case", CASES.values(), ids=CASES.keys())
def test_one_mistake_in_one_file(fraud, case):
    file, old, new, on_line, where, message, hint = case
    fraud.replace(file, old, new)
    lines = fraud.read(file).splitlines()
    line = next(
        i for i, text in enumerate(lines, 1) if on_line in text and not text.startswith("  systems")
    )
    expected_line = 1 if where == "version" and "Missing" in message else line
    assert fraud.new_problems() == [error(file, expected_line, where, message, hint)]
    assert fraud.load().failed_step is Step.CHECK_ALONE


@pytest.mark.parametrize("text", ["", "# only a comment\n"])
def test_s03_empty_file(fraud, text):
    fraud.write(CURRENCY, text)
    assert fraud.new_problems() == [error(CURRENCY, 1, "version", 'Missing "version".')]


def test_s04_list_instead_of_fields(fraud):
    fraud.write(CURRENCY, "- version: 1\n")
    [problem] = fraud.new_problems()
    assert problem.message == "This must contain fields, such as name: value."


def test_s09_every_problem_in_a_file(fraud):
    fraud.replace(FEATURES, "covers: { clean-transactions: 30d }", "covers: 30d")
    fraud.replace(FEATURES, "      - { connection: loki", "    log:\n      - { connection: loki")
    fraud.replace(FEATURES, "    logs:\n    log:", "    log:")
    assert [p.where for p in fraud.new_problems()] == [
        "build-features.covers",
        "stream-features.log",
    ]


@pytest.mark.parametrize("value", ["30 days", "0d", "-1d", "1.5h", "1w", "30", "d", "''"])
def test_s13_s14_bad_durations(fraud, value):
    fraud.replace(FEATURES, "clean-transactions: 30d", f"clean-transactions: {value}")
    [problem] = fraud.new_problems()
    assert problem.where == "build-features.covers.clean-transactions"
    assert problem.message == "This is not a valid duration."


def test_s11_longest_name_is_accepted(fraud):
    fraud.write("pipelines/x.yaml", f"version: 1\ndatasets:\n  {'a' * 63}: {{ external: true }}\n")
    assert [p.message for p in fraud.new_problems()] == [
        "This has no evidence, so it cannot be checked."
    ]


@pytest.mark.parametrize(("length", "ok"), [(500, True), (501, False)])
def test_s19_description_length(fraud, length, ok):
    old = "Card payments with the amount converted to US dollars."
    fraud.replace(CURRENCY, old, "x" * length)
    assert (fraud.new_problems() == []) is ok


def test_s21_dots_in_a_column_name(fraud):
    fraud.replace(FEATURES, "[txn-events.user_id]", "[txn-events.user.id]")
    process = fraud.load().config.map.processes["stream-features"]
    [[source]] = process.derives.values()
    assert (source.dataset, source.column) == ("txn-events", "user.id")


def test_s23_system_without_features(fraud):
    fraud.write(FRAUD, "version: 1\nsystems:\n  fraud: {}\n")
    assert fraud.new_problems() == [error(FRAUD, 3, "fraud.features", 'Missing "features".')]
