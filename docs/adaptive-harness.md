# Adaptive chess harness

`agent.py` shares one strategy between a local gateway and hosted chess.v1 games.
The agent never submits a move from its own search result: it submits a completed
inference request ID, verifies that the trace belongs to the current entry,
attempt, barrier and FEN, then plays only the gateway-decoded `selected_move`.
Raw output and usage stay in the gateway trace attached as action evidence.

## Search policy

The native core uses the pinned Disservin chess rules library for legal moves and
board operations. Search is original alpha-beta code with iterative deepening,
quiescence, move ordering, a single thread, and a 32 MiB transposition table. Its
evaluation covers material, attack mobility, development, pawn structure, king
safety, and king activity in simplified endgames. Root lines use the same fully
completed depth and report scores and short principal variations. The complete
initial FEN and UCI game history are replayed for every search, preserving the
repetition and fifty-move state.

The core checks every legal move for mate in one first. It removes moves that let
the opponent force mate on the next move when at least one safe alternative
exists. The native mate result uses the same seven-column record as ordinary
search results; the Python bridge also accepts the old four-column mate record.
The Python controller asks for a singleton confirmation on forced or clear
choices. Ordinary singletons use UCI decoding. A proven mate is confirmed through
a one-item `candidate_index` list, so the gateway maps only index zero to the
mating move and cannot accept a different legal move. With
`adaptive_candidate_reasoning: true`, close top choices no more than 30
centipawns apart are offered as zero-based candidates and decoded by the gateway.
This remains off by default until paired games establish that it improves
strength.

Clock budgets scale from 6 seconds for quiet openings, 11 seconds for ordinary
positions, and 19 seconds for tactical positions at a 600-second starting clock.
The search caps ordinary turns at 25 seconds and reserves delivery time. Below
60 seconds it shortens search and disables medium/high effort; below 15 seconds it
uses `none` effort. Inference latency is tracked by effort for the life of the
game. A short singleton inference starts after the first completed search depth
while native search continues. Later output replaces it only when another
completed, current and legal model selection arrives.

## Pondering and evidence reuse

With `ponder: true`, the agent searches for three likely opponent replies and
requests a short model-backed response for each resulting position. It keeps one
request outstanding at a time. Matching work is retained only when the actual
move history, FEN, attempt and barrier match. Corrections cancel stale work;
cache entries from another attempt or suspension barrier are discarded.

Reasoning controls are enabled for the supplied llama.cpp development gateway.
Set `reasoning_controls: false` if a deployment rejects `reasoning_effort`; the
gateway otherwise chooses its configured default behavior. The harness respects
the advertised output-token ceiling. An emergency candidate selection also goes
through inference and does not substitute a local move if the model fails.

## Local K2-Horizon development

The organizer's development instructions use this built server and model:

```sh
/Users/pixel/Downloads/llama.cpp-k2-horizon/build/bin/llama-server \
  -m /Users/pixel/Downloads/K2-Horizon-4B-Q4_K_M.gguf \
  -c 4096 -ngl 99 -np 4 --host 127.0.0.1 --port 8081 \
  --alias horizon-dev --jinja --reasoning auto --temp 0.2 --no-webui
```

The harness talks to the chess inference gateway, which forwards requests to this
llama.cpp worker. It does not call the model server directly. Configure the
gateway's `llamacpp` backend and point its model URL to `http://127.0.0.1:8081`.

## Verification limits

`tests/test_search.py` compares native move generation with python-chess for
castling, en passant, promotion and history-bearing positions. The SDK lifecycle
checker exercises selection evidence, off-turn analysis, correction, pause/resume
and shutdown against a fake model. These checks establish protocol behavior, not
playing strength. The 10+0 paired comparison of singleton, candidate and pondered
strategies still needs to be run against a real practice model and evaluator before
changing the conservative candidate default.
