import argparse
import json
import sys


def main():
    parser = argparse.ArgumentParser(prog="chess-sdk")
    commands = parser.add_subparsers(dest="subcommand", required=True)
    run = commands.add_parser("run", help="Run the optional Python starter")
    run.add_argument("--agent", default="agent:choose")
    check = commands.add_parser("check", help="Check any harness against the local mock protocol")
    check.add_argument("--agent", default="agent:choose")
    check.add_argument("--colour", choices=["white", "black"], default="white")
    check.add_argument("--timeout", type=float, default=15)
    check.add_argument("--report")
    check.add_argument(
        "--command",
        dest="executable",
        nargs=argparse.REMAINDER,
        help="Alternate executable and arguments; put this option last",
    )
    args = parser.parse_args()
    if args.subcommand == "run":
        from .runner import Harness, load_agent

        Harness(load_agent(args.agent)).run()
    else:
        from .check import check_harness

        result = check_harness(
            args.executable or [sys.executable, "-m", "chess_sdk", "run", "--agent", args.agent],
            colour=args.colour,
            timeout=args.timeout,
        )
        if args.report:
            from pathlib import Path

            path = Path(args.report)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps(result, indent=2))
        sys.exit(0 if result["passed"] else 1)
