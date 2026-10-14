# ChessEngine: SDK-derived test harness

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

Install uv 0.11.28 for the Python starter and checker. The project defaults to
Python 3.12 and uses the committed `uv.lock`.

```sh
cd ~/chessEngine
uv sync --locked --extra dev
uv run --locked --extra dev chess-sdk check --report reports/check.json
uv run --locked --extra dev chess-sdk check --colour black
```

The starter now contains an adaptive harness: [`agent.py`](agent.py) owns protocol
strategy and inference evidence, [`search.py`](search.py) streams results from an
original C++ iterative-deepening alpha-beta search, and the pinned single-header
rules library lives in [`native/include`](native/include). The native core uses a
32 MiB transposition table and one search thread. The model chooses every final
move through the gateway's validated move decoder: ordinary singleton choices
use UCI, forced mate-in-one choices use a one-item `candidate_index` list so the
gateway cannot accept a different legal move, and multi-candidate choices use
`candidate_index`. Candidate comparison and pondering are configurable in
[`submission.json`](submission.json). Candidate reasoning is enabled adaptively:
the harness compares close choices when the clock and measured inference latency
allow it, and uses singleton confirmation for clear or forced choices.
Search, clock and evidence policies are described in
[`docs/adaptive-harness.md`](docs/adaptive-harness.md).

Use the organizer's pinned llama.cpp runtime with `--reasoning auto`.
The harness reads supported reasoning controls from initialization and omits them
for older or unsupported gateways. `harness_config.reasoning_controls: false`
disables participant reasoning controls explicitly. Hosted entries still call the
organizer gateway only. The Docker build
compiles the C++ core in a separate offline builder stage.

The runner handles stdin, correction notifications, stale analysis, cancellation
and suspension. Search history is reconstructed from the initial FEN and UCI move
list so repetition and the fifty-move counter remain in the board state.
It runs once per game and retains process memory.

The checker starts a temporary local inference gateway with a **fake model**.
It checks the handshake, off-turn behavior, evidence, correction, pause/resume and
shutdown. Passing it establishes local compatibility, not playing strength,
complete rules compliance, sandbox safety or official acceptance.

You may replace the entire starter. Check any executable with:

```sh
uv run --locked --extra dev chess-sdk check --report reports/custom.json --command ./your-agent
```

Everything following `--command` is your executable and its arguments. Run from
the directory your agent expects. The checker supplies the socket and credential;
there is no need to download a model for these checks.

## Choose an approved model

Set `model_id` in [`submission.json`](submission.json) to one of these IDs.
Only the **Q4_K_M** GGUF variant is allowed. The starter defaults to `qwen`.

| `model_id` | Allowed model |
|---|---|
| `horizon` | [K2-Horizon-3.7B (Q4_K_M)](https://huggingface.co/NANI-Nithin/K2-Horizon-3.7B-GGUF) |
| `qwen` | [Qwen3.8-4B-Distill (Q4_K_M)](https://huggingface.co/empero-ai/Qwen3.8-4B-Distill-GGUF) |
| `nemotron` | [NVIDIA Nemotron-3-Nano-4B (Q4_K_M)](https://huggingface.co/lmstudio-community/NVIDIA-Nemotron-3-Nano-4B-GGUF) |
| `gemma` | [Gemma-4-E4B-it (Q4_K_M)](https://huggingface.co/unsloth/gemma-4-E4B-it-GGUF) |

[`rules/approved-models.json`](rules/approved-models.json) records the exact
GGUF filenames, repository revisions, SHA-256 hashes and pinned download links
used in the RunPod rehearsals. These are GGUF serving identities; they do not
identify a compatible original checkpoint for LoRA training.

Your hosted container does not download or load these models. The organizer
runs a separate inference process for each player and game attempt; you call
it through the scoped local inference API. Local practice may use the pinned
downloads. Keep `adapter: null` until per-base adapter compatibility and training
checkpoint revisions are published.

## Interface and submission

| Read | Purpose |
|---|---|
| [Rules](rules/RULES.md) | Confirmed competition rules and pending event parameters |
| [Process protocol](docs/protocol.md) | Exact stdin/stdout events and move envelope |
| [Inference API](docs/inference.md) | Authenticated queued generation and move evidence |
| [Structured moves and reasoning](docs/reasoning.md) | Shared SDK contract, native thinking and output budgets |
| [Adaptive harness](docs/adaptive-harness.md) | Test-harness candidate selection, clock policy and reasoning effort |
| [Custom agents](docs/custom-agents.md) | Framework freedom and optional Python helper contract |
| [Personal Stockfish practice](docs/practice.md) | Local GGUF or custom agent play, selectable colour/engine level/clocks |
| [Docker guide](docs/docker.md) | Offline builds, runtime limits and submission preparation |
| [JSON Schema](src/chess_sdk/schemas/chess-v1.json) | Machine-readable protocol definitions |
| [Development settings](rules/development.json) | Provisional values matching the organizer engine |

The [`Dockerfile`](Dockerfile) is editable. Declare dependencies with `uv add PACKAGE` in
[`pyproject.toml`](pyproject.toml), prepare the vendored wheels, and build
with networking disabled. See the Docker guide for the complete sequence.
[`submission.json`](submission.json) records your selected approved model,
optional adapter directory and harness configuration. Select one of the IDs
above before submitting your repository and exact commit.

There is one editable starter and no separate example collection. The organizer
engine lives in `~/Chess`, and the personal Stockfish practice service lives in
`~/triad-tactics-stockfish-practice`. This SDK includes a practice client and
CLI; it does not run the Stockfish service. See [personal practice](docs/practice.md).

## SDK verification

```sh
uv run --locked --extra dev pytest -q
uv run --locked --extra dev ruff check src agent.py scripts tests
```

The optional `tests/test_evaluator.py` integration requires the separate organizer
engine and its installed dependencies. Run it using that engine's Python with
`CHESS_ARENA_PATH` set to its repository; `CHESS_ARENA_CONFIG` can select a running
model backend. It creates an isolated in-memory development event, checks paired
pause/resume, and verifies six model-backed moves. It does not change an existing
event database or confer official approval. Local reports are written to ignored
`reports/` files. The standard SDK test run skips this integration when the engine
is absent.

To repeat the same fixture for all four live workers using this updated harness:

```sh
uv run --locked --extra dev python scripts/check_models.py --arena ~/Chess \
  --config /path/to/live-worker-config.json --python ~/Chess/.venv/bin/python
```

The participant subprocess uses this harness's `.venv`; the selected `--python`
must also have the organizer dependencies and pytest installed. Each fixture uses
an isolated development event. Aggregate results and logs go into `reports/`.
All four approved models passed this six-ply fixture on 13 October 2026; see
[verified smoke tests](docs/reasoning.md#verified-smoke-tests-13-october-2026).
