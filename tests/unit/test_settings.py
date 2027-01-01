import pytest

from polyidus.settings import SecretError, SecretRef, Settings, SettingsError, load_settings

GOOD = """\
submitters:
  job:
    token: "env:JOB_TOKEN"
    systems: [churn]
"""


@pytest.fixture
def load(tmp_path):
    def load(text: str) -> Settings:
        path = tmp_path / "polyidus.yaml"
        path.write_text(text, encoding="utf-8")
        return load_settings(path)

    return load


def test_settings(load, tmp_path):
    settings = load(GOOD)
    assert settings.database == tmp_path / "polyidus.db"
    assert settings.submitters["job"].systems == ["churn"]
    assert settings.submitters["job"].token == SecretRef("env:JOB_TOKEN")
    assert load("database: data/x.db\n" + GOOD).database == tmp_path / "data" / "x.db"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "file: "),
        ("database: x.db\n", "submitters: Field required"),
        ("submitters: {}\n", "submitters: "),
        (GOOD + "paths: {}\n", "paths: Extra inputs"),
        (GOOD.replace("[churn]", "[]"), "submitters.job.systems: "),
        (GOOD.replace("token:", "tokn:"), "submitters.job.token: Field required"),
        (GOOD + "    systems: [fraud]\n", ":5: 'systems' is written twice"),
        (GOOD + "  job: {}\n", ":5: 'job' is written twice"),
        ("submitters: [\n", "this is not valid YAML"),
        ("a: !!python/object:os.system {}\n", "this is not valid YAML"),
        ("a: 2027-13-45\n", "this is not valid YAML"),
    ],
)
def test_mistakes_are_named(load, text, message):
    with pytest.raises(SettingsError) as e:
        load(text)
    assert message in str(e.value)


@pytest.mark.parametrize(
    "text",
    [
        GOOD.replace("env:JOB_TOKEN", "hunter2"),
        GOOD.replace("env:JOB_TOKEN", "file:hunter2"),
        GOOD.replace('"env:JOB_TOKEN"', "[hunter2]"),
        GOOD.replace('"env:JOB_TOKEN"', '"hunter2'),
        GOOD.replace('"env:JOB_TOKEN"', "{ hunter2"),
    ],
)
def test_a_secret_written_by_mistake_is_never_repeated(load, text):
    with pytest.raises(SettingsError) as e:
        load(text)
    assert "hunter2" not in str(e.value)


def test_file_that_is_not_text(tmp_path):
    (tmp_path / "x.yaml").write_bytes(b"\xff\xfe\x00")
    with pytest.raises(SettingsError, match="not UTF-8"):
        load_settings(tmp_path / "x.yaml")


def test_secrets_are_read_from_a_file_or_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("A_SECRET", "one")
    assert SecretRef("env:A_SECRET").read() == "one"
    file = tmp_path / "secret"
    file.write_text("two\n", encoding="utf-8")
    assert SecretRef(f"file:{file}").read() == "two"


@pytest.mark.parametrize("content", [None, "", " \n"])
def test_absent_or_empty_secret(tmp_path, content):
    file = tmp_path / "secret"
    if content is not None:
        file.write_text(content, encoding="utf-8")
    with pytest.raises(SecretError):
        SecretRef(f"file:{file}").read()
