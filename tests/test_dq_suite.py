"""
Data tests generated from config/dq_suite.yaml - one pytest test per check.

    pytest tests/test_dq_suite.py -v                 # all layers
    pytest tests/test_dq_suite.py -v -m gold         # one layer
    pytest tests/test_dq_suite.py -v -k pii          # by keyword

Critical checks fail the test. Warnings are reported as xfail so the run
stays green but the finding is visible.
"""
from pathlib import Path

import pytest
import yaml

from dqf.runner import run_check

_SUITE = yaml.safe_load((Path(__file__).resolve().parent.parent / "config" / "dq_suite.yaml").read_text())


def _params():
    for c in _SUITE["checks"]:
        yield pytest.param(c, id=c["id"], marks=getattr(pytest.mark, c.get("layer", "misc")))


@pytest.mark.parametrize("check_cfg", list(_params()))
def test_data_quality(ctx, check_cfg):
    r = run_check(ctx, check_cfg)
    if r.status == "ERROR":
        pytest.fail(f"check crashed: {r.message}")
    if r.status == "FAIL" and r.severity == "warning":
        pytest.xfail(f"WARNING {r.message}")
    assert r.status == "PASS", f"{r.message}\nsample failures: {r.sample}"
