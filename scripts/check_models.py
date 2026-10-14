"""Run the SDK-derived harness against each live model in an organizer config."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arena", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--python", default=sys.executable, help="Python with organizer and test dependencies")
    parser.add_argument("--models", nargs="+", default=["horizon", "qwen", "nemotron", "gemma"])
    parser.add_argument("--report", type=Path, default=Path("reports/model-checks.json"))
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    arena = args.arena.resolve()
    config = json.loads(args.config.read_text())
    unknown = set(args.models) - config["models"].keys()
    if unknown:
        parser.error(f"Models missing from config: {', '.join(sorted(unknown))}")
    if not (root / ".venv/bin/python").exists():
        parser.error("Create this harness's .venv first; the fixture runs participants with it")
    report_path = args.report.resolve()
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report = {"passed": False, "results": []}
    with tempfile.TemporaryDirectory(prefix="chess-model-check-") as directory:
        for model in args.models:
            selected = dict(config)
            selected["models"] = {model: config["models"][model]}
            config_path = Path(directory) / "config.json"
            config_path.write_text(json.dumps(selected))
            artifact = root / "reports" / f"evaluator-{model}.json"
            # Do not mistake a previous fixture's report for this run's evidence.
            if artifact.exists():
                artifact.unlink()
            env = os.environ | {
                "CHESS_ARENA_PATH": str(arena),
                "CHESS_ARENA_CONFIG": str(config_path),
                "PYTHONPATH": os.pathsep.join([str(arena / "src"), str(root / "src"), os.environ.get("PYTHONPATH", "")]),
            }
            started = time.monotonic()
            print(f"Testing {model} through chessEngine", flush=True)
            result = {"model": model, "passed": False}
            try:
                run = subprocess.run(
                    [args.python, "-m", "pytest", "-q", "tests/test_evaluator.py", "--tb=short"],
                    cwd=root, env=env, capture_output=True, text=True, timeout=180,
                )
                log = report_path.parent / f"engine-{model}.log"
                log.write_text(run.stdout + run.stderr)
                result["log"] = str(log)
                if artifact.exists():
                    evidence = json.loads(artifact.read_text())
                    result["report"] = evidence
                    result["passed"] = run.returncode == 0 and evidence.get("passed") is True
            except (subprocess.TimeoutExpired, OSError, ValueError) as exc:
                result["error"] = str(exc)
            result["seconds"] = round(time.monotonic() - started, 2)
            report["results"].append(result)
            report_path.write_text(json.dumps(report, indent=2) + "\n")
            print(f"{'PASS' if result['passed'] else 'FAIL'} {model}", flush=True)
    report["passed"] = bool(report["results"]) and all(r["passed"] for r in report["results"])
    report_path.write_text(json.dumps(report, indent=2) + "\n")
    print(f"Report: {report_path}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
