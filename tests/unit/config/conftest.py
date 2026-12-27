import pytest
from config_helpers import ConfigFolder


@pytest.fixture
def fraud(tmp_path) -> ConfigFolder:
    return ConfigFolder(tmp_path / "config")
