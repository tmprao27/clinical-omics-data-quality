import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dqf.runner import load_suite, build_context  # noqa: E402

SUITE_PATH = ROOT / "config" / "dq_suite.yaml"
DATA_ROOT = ROOT / "data"


def pytest_addoption(parser):
    parser.addoption("--data-root", default=str(DATA_ROOT), help="folder holding raw/conformed/gold")


@pytest.fixture(scope="session")
def suite():
    return load_suite(SUITE_PATH)


@pytest.fixture(scope="session")
def ctx(request, suite):
    # Loaded once per session: every data test reuses the same in-memory tables
    return build_context(suite, Path(request.config.getoption("--data-root")))
