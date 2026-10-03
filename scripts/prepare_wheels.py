#!/usr/bin/env python3
"""Download Linux runtime wheels before the organizer's offline image build."""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def prepare(args):
    destination = ROOT / "vendor" / ("check-wheels" if args.check else "wheels")
    requirements = ROOT / ("requirements-check.txt" if args.check else "requirements.txt")
    with tempfile.TemporaryDirectory(prefix="wheel-prepare-") as folder:
        command = [sys.executable, "-m", "pip"]
        if args.check:
            # chess is pure Python but distributed as source. Build it before capture.
            command += ["wheel", "--no-deps", "--wheel-dir", folder, "-r", str(requirements)]
        else:
            command += [
                "download",
                "--dest",
                folder,
                "--only-binary=:all:",
                "--platform",
                args.platform,
                "--python-version",
                args.python,
                "--implementation",
                "cp",
                "--abi",
                "cp" + args.python.replace(".", ""),
                "-r",
                str(requirements),
            ]
        subprocess.run(command, check=True)
        wheels = sorted(Path(folder).glob("*.whl"))
        if not wheels:
            raise RuntimeError("No wheels prepared")
        if args.check and any(not p.name.endswith("-none-any.whl") for p in wheels):
            raise RuntimeError("Checker dependencies must be pure Python")
        destination.mkdir(parents=True, exist_ok=True)
        # This directory is generated. Remove obsolete wheels to prevent ambiguous installs.
        for old in destination.glob("*.whl"):
            old.unlink()
        manifest = {}
        for wheel in wheels:
            shutil.copy2(wheel, destination / wheel.name)
            manifest[wheel.name] = hashlib.sha256(wheel.read_bytes()).hexdigest()
        (destination / "SHA256SUMS.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Prepared {len(wheels)} wheels in {destination}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", default="manylinux2014_x86_64")
    parser.add_argument("--python", default="312")
    parser.add_argument("--check", action="store_true")
    prepare(parser.parse_args())
