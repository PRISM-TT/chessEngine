# Chess participant SDK

Build your own agent for Triad Tactics Chess. **Use any language, framework, agent
harness, or internal architecture.** LangChain, Pi, a custom planner, and a plain
program are all viable choices. The evaluator only speaks the published process
and inference protocols; using this Python package is optional.

Framework freedom does not change the event rules: the approved organizer-served
LLM selects the final move, and imported chess engines are prohibited during
hosted evaluation. See [the rules](rules/RULES.md).

This repository is a **development starter**, not an official event release.
Clock values, approved model revisions, adapter details and container allocations
must be published by the organizers before official submission opens.

## Start building

Requires Python 3.11+ for the optional Python starter and checker.

```sh
cd ~/chessSDK
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev]'
chess-sdk check --report reports/check.json
chess-sdk check --colour black
```

Edit [`agent.py`](agent.py). Its `choose(context)` function receives the current
position, clocks and inference client, and returns a model-backed decision.
The provided runner handles stdin, correction notifications, stale analysis,
cancellation and suspension. It runs once per game and retains process memory.

The checker starts a temporary local inference gateway with a **fake model**.
It checks the handshake, off-turn behavior, evidence, correction, pause/resume and
shutdown. Passing it establishes local compatibility, not playing strength,
complete rules compliance, sandbox safety or official acceptance.

You may replace the entire starter. Check any executable with:

```sh
chess-sdk check --report reports/custom.json --command ./your-agent
```

Everything following `--command` is your executable and its arguments. Run from
the directory your agent expects. The checker supplies the socket and credential;
there is no need to download a model for these checks.

## Interface and submission

| Read | Purpose |
|---|---|
| [Rules](rules/RULES.md) | Confirmed competition rules and pending event parameters |
| [Process protocol](docs/protocol.md) | Exact stdin/stdout events and move envelope |
| [Inference API](docs/inference.md) | Authenticated queued generation and move evidence |
| [Custom agents](docs/custom-agents.md) | Framework freedom and optional Python helper contract |
| [Personal Stockfish practice](docs/practice.md) | Local agent play, selectable colour/level/clocks and continuous rating |
| [Docker guide](docs/docker.md) | Offline builds, runtime limits and submission preparation |
| [JSON Schema](src/chess_sdk/schemas/chess-v1.json) | Machine-readable protocol definitions |
| [Development settings](rules/development.json) | Provisional values matching the organizer engine |

The [`Dockerfile`](Dockerfile) is editable. Keep dependencies in
[`requirements.txt`](requirements.txt), prepare the vendored wheels, and build
with networking disabled. See the Docker guide for the complete sequence.
[`submission.json`](submission.json) records your selected approved model,
optional adapter directory and harness configuration. Replace its model ID with
an organizer-published ID before submitting your repository and exact commit.

There is one editable starter and no separate example collection. The organizer
engine lives in `~/Chess`, and the personal Stockfish/rating service lives in
`~/stockfishAPI`. This SDK includes a practice client and CLI; it does not run
either organizer service. See [personal practice](docs/practice.md).

## SDK verification

```sh
python -m pytest -q
ruff check src agent.py scripts tests
```

The optional `tests/test_evaluator.py` integration requires the separate organizer
engine and its installed dependencies. Run it using that engine's Python with
`CHESS_ARENA_PATH` set to its repository; `CHESS_ARENA_CONFIG` can select a running
model backend. It creates an isolated in-memory development event, checks paired
pause/resume, and verifies six model-backed moves. It does not change an existing
event database or confer official approval. Local reports are written to ignored
`reports/` files. The standard SDK test run skips this integration when the engine
is absent.
