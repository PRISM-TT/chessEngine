"""Python bridge to the original native alpha-beta search core."""

from __future__ import annotations

import os
import shlex
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Candidate:
    uci: str
    score: int
    pv: tuple[str, ...]


@dataclass(frozen=True)
class SearchLine:
    depth: int
    best: str
    score: int
    gap: int
    candidates: tuple[Candidate, ...]
    stable_depths: int
    nodes: int


def _binary() -> list[str]:
    override = os.environ.get("CHESS_SEARCH_BINARY")
    if override:
        return shlex.split(override)
    for candidate in (Path("/usr/local/bin/chess-search"), ROOT / "native/build/chess-search"):
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return [str(candidate)]
    source = ROOT / "native/src/search.cpp"
    header = ROOT / "native/include/chess.hpp"
    output = Path(tempfile.gettempdir()) / "testmodel-chess-search"
    with _BUILD_LOCK:
        if not output.is_file() or output.stat().st_mtime < max(source.stat().st_mtime, header.stat().st_mtime):
            subprocess.run(
                ["c++", "-std=c++17", "-O3", "-DNDEBUG", "-I", str(header.parent), str(source), "-o", str(output)],
                check=True,
                stdout=subprocess.DEVNULL,
            )
    return [str(output)]


_BUILD_LOCK = threading.Lock()


class NativeSearch:
    def __init__(self, *, initial_fen, moves, target_fen, budget_ms, max_depth=32, cancel=None):
        self.initial_fen = initial_fen
        self.moves = tuple(moves)
        self.target_fen = target_fen
        self.budget_ms = max(1, int(budget_ms))
        self.max_depth = max(1, int(max_depth))
        self.cancel = cancel or threading.Event()
        self.process = None

    def lines(self):
        history = ",".join(self.moves)
        message = "\t".join(
            (self.initial_fen, history, self.target_fen, str(self.budget_ms), str(self.max_depth))
        ) + "\n"
        self.process = subprocess.Popen(
            _binary(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        assert self.process.stdin and self.process.stdout
        self.process.stdin.write(message)
        self.process.stdin.close()
        try:
            for line in self.process.stdout:
                if self.cancel.is_set():
                    self.stop()
                    return
                fields = line.rstrip("\n").split("\t")
                if fields[0] == "terminal":
                    return
                # Older native binaries emit an immediate-mate record with four
                # columns. Accept it so a stale binary cannot send the agent into
                # its all-legal-moves emergency fallback.
                if len(fields) == 4:
                    depth, best, score, pv = fields
                    score = int(score)
                    pv_moves = tuple(pv.split())
                    if score < 29000 or not pv_moves or pv_moves[0] != best:
                        continue
                    yield SearchLine(
                        int(depth),
                        best,
                        score,
                        32000,
                        (Candidate(best, score, pv_moves),),
                        1,
                        0,
                    )
                    continue
                if len(fields) != 7:
                    continue
                depth, best, score, gap, candidates_raw, stable, nodes = fields
                candidates = []
                for raw in candidates_raw.split("|"):
                    uci, cp, pv = raw.split(":", 2)
                    candidates.append(Candidate(uci, int(cp), tuple(pv.split())))
                yield SearchLine(
                    int(depth), best, int(score), int(gap), tuple(candidates), int(stable), int(nodes)
                )
            return_code = self.process.wait()
            errors = self.process.stderr.read() if self.process.stderr else ""
            if return_code:
                raise RuntimeError(f"Native chess search exited with {return_code}: {errors.strip()}")
        finally:
            self.stop()

    def stop(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()


def native_legal_moves(initial_fen, moves, target_fen):
    message = "\t".join(
        (initial_fen, ",".join(moves), target_fen, "1", "1")
    ) + "\n"
    result = subprocess.run(
        [*_binary(), "--legal"],
        input=message,
        text=True,
        check=True,
        capture_output=True,
        timeout=5,
    )
    return result.stdout.strip().split()
