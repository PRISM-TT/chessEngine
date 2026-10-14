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
`adaptive_candidate_reasoning: true` (the supplied default), up to three legal
choices are offered as zero-based candidates and decoded by the gateway. Stable
quiet positions use a 30-centipawn window; tactical or unstable search results
use 80 centipawns. A stable lead of at least 80 centipawns, a proven mate or a
single available choice uses singleton confirmation. Set this flag to `false`
for paired comparisons against the singleton baseline. Enabling the policy does
not establish that reasoning improves strength; full paired games are pending.

## Adaptive reasoning

The harness reads the current clock again just before inference. The thinking-token budget depends
on the number of choices, completed search depth, stability of the best move,
candidate score gap, whether checks/captures/promotions are available, and the
measured end-to-end cost of each effort level. It never requests reasoning merely
to confirm a single candidate. See the shared [reasoning contract](reasoning.md)
for differences between Horizon's effort formats and other models' on/off modes.

| Situation | Preferred thinking budget and total token cap |
|---|---|
| Singleton, proven mate, fewer than 15 seconds, or fewer than 64 permitted output tokens | 0 thinking tokens, up to 16 total tokens |
| Stable best move with an 80-centipawn lead | 0 thinking tokens, up to 16 total tokens |
| Multiple choices, uncertain tactical position, search depth at least 3, at least 120 seconds | 224 thinking tokens, up to 256 total tokens |
| Multiple choices, unstable or close search results, depth at least 2, at least 60 seconds | 96 thinking tokens, up to 128 total tokens |
| Other multiple-choice positions | 32 thinking tokens, up to 64 total tokens |

The harness chooses its own output ceiling (512 by default, configurable through
`harness_config.max_tokens`). The organizer advertises no output or reasoning
ceiling. The preferred budget tier is downgraded until its token cap fits this harness
preference and its estimated latency fits 80% of the per-request allowance. Estimates begin at
0.8/1.5/4/8 seconds for none/low/medium/high and learn from real completed
responses using a 25% margin and a moving average. Timeouts raise the estimate;
fake checker timings do not calibrate it. These labels describe this harness's
budget tiers; the request uses `reasoning_budget_tokens` directly. Native thinking
is preconfigured by the gateway, so the harness does not need a per-model effort
setting. `harness_config.reasoning_effort` remains an optional advanced override. These are provisional scheduling
heuristics, not claims of measured latency for every model or GPU.

The allowance reserves delivery time, estimates 18–50 remaining decisions from
piece count, and spends 40% of that per-decision clock share in quiet positions
or 65% in tactical positions, capped at 12 seconds. Pondering is capped at 8
seconds per request and remains cancellable when its predicted position becomes
obsolete. Under severe clock pressure, a short no-thinking allowance takes
precedence over the normal allocation. Thinking gets at most `max_tokens - 32`
tokens, leaving this harness's suggested answer headroom. A total 64/128/256-token cap
therefore permits at most 32/96/224 thinking tokens.

Early search produces a singleton safety request while search continues. When
the final completed depth has several plausible choices and time remains, a
later bounded request compares them. Only a completed valid selection replaces
the earlier evidence. A failed or timed-out refinement retains the earlier
completed selection. There is no SDK-chosen move without organizer evidence.

If the early request fails, the safety path retries a constrained selection at
most twice. Its deadline includes the measured no-thinking request latency plus
0.75 seconds, with a 1.5-second minimum when the clock permits, and always leaves
0.2 seconds for delivery. Recovery allows up to 64 total output tokens within the
participant's configured cap. This prevents reusing the same short per-turn
allowance after a timeout. Forced moves and the no-completed-search emergency
path use the same recovery policy. Every recovered move still requires completed,
current organizer inference evidence.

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

Reasoning controls are enabled when advertised by the captured entry's gateway.
Set `reasoning_controls: false` to omit them; missing/empty startup capabilities
also omit them. The gateway otherwise chooses its configured default behavior.
The harness respects its participant-chosen output budget and the model context
window. An emergency candidate selection also goes through inference and does not substitute a local move if the model fails.

## Local K2-Horizon development

The organizer's development instructions use this built server and model:

```sh
/Users/pixel/Chess/reports/llama-runtime/build/bin/llama-server \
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
making claims about the adaptive policy's playing strength.
