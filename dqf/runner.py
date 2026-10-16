"""
Config-driven data quality runner.

    python -m dqf.runner --suite config/dq_suite.yaml --data data --report reports

Exit code 1 if any CRITICAL check fails, so CI/CD (or Step Functions) can gate
promotion from conformed to gold.
"""
import argparse
import html
import json
import sys
import time
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dqf.checks import REGISTRY, Context  # noqa: E402
from pipeline.common import read_table  # noqa: E402


@dataclass
class Result:
    id: str
    check: str
    layer: str
    severity: str
    status: str
    failed: int
    message: str
    sample: list
    ms: int


def load_suite(path):
    return yaml.safe_load(Path(path).read_text())


def build_context(suite, data_root: Path) -> Context:
    datasets = {}
    for name, spec in suite["datasets"].items():
        datasets[name] = read_table(data_root / spec["layer"], spec["table"])
    paths = {k: data_root / v for k, v in suite.get("raw_paths", {}).items()}
    return Context(datasets=datasets, paths=paths)


def run_check(ctx, c) -> Result:
    params = {k: v for k, v in c.items() if k not in ("id", "check", "severity", "layer", "description")}
    t0 = time.perf_counter()
    try:
        failed, sample, msg = REGISTRY[c["check"]](ctx, **params)
        status = "PASS" if failed == 0 else "FAIL"
    except Exception as e:  # a broken check is itself a finding
        failed, sample, msg, status = -1, [], f"{type(e).__name__}: {e}", "ERROR"
    return Result(c["id"], c["check"], c.get("layer", ""), c.get("severity", "critical"),
                  status, failed, msg, sample, int((time.perf_counter() - t0) * 1000))


def run_suite(suite, ctx):
    return [run_check(ctx, c) for c in suite["checks"]]


def write_reports(results, out: Path):
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).isoformat()
    payload = {"run_at": stamp, "results": [asdict(r) for r in results]}
    (out / "dq_results.json").write_text(json.dumps(payload, indent=2, default=str))
    colour = {"PASS": "#1a7f37", "FAIL": "#cf222e", "ERROR": "#9a6700"}
    rows = "".join(
        f"<tr><td>{r.layer}</td><td>{html.escape(r.id)}</td><td>{r.check}</td><td>{r.severity}</td>"
        f"<td style='color:{colour[r.status]};font-weight:600'>{r.status}</td>"
        f"<td>{r.failed}</td><td>{html.escape(r.message)}</td></tr>" for r in results)
    p = sum(r.status == "PASS" for r in results)
    (out / "dq_report.html").write_text(
        f"<html><head><meta charset='utf-8'><title>DQ Report</title><style>body{{font-family:Arial;"
        f"margin:24px}}td,th{{border:1px solid #ddd;padding:6px;font-size:13px}}table{{border-collapse:"
        f"collapse}}th{{background:#f3f3f3}}</style></head><body><h2>CLIN-001 Data Quality Report</h2>"
        f"<p>Run {stamp} &middot; {p}/{len(results)} checks passed</p><table><tr><th>Layer</th>"
        f"<th>ID</th><th>Check</th><th>Severity</th><th>Status</th><th>Failed</th><th>Detail</th>"
        f"</tr>{rows}</table></body></html>")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--suite", default="config/dq_suite.yaml")
    ap.add_argument("--data", default="data")
    ap.add_argument("--report", default="reports")
    a = ap.parse_args()
    suite = load_suite(a.suite)
    results = run_suite(suite, build_context(suite, Path(a.data)))
    write_reports(results, Path(a.report))
    for r in results:
        print(f"[{r.status:5}] {r.severity:8} {r.layer:9} {r.id:38} {r.message}")
    crit = [r for r in results if r.status != "PASS" and r.severity == "critical"]
    print(f"\n{len(results) - len([r for r in results if r.status != 'PASS'])}/{len(results)} passed; "
          f"{len(crit)} critical failures")
    sys.exit(1 if crit else 0)


if __name__ == "__main__":
    main()
