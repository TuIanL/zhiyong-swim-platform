import pytest

from support import initialize_runtime


@pytest.fixture
def root(tmp_path):
    return initialize_runtime(tmp_path / "ledger")
