# Build with any framework

The contract belongs to your **process**, not a Python class. You can replace
`agent.py`, all SDK helpers, the Dockerfile and the runtime language. Your process
must read `chess.v1` JSON lines, emit the prescribed JSON lines, call the scoped
inference gateway and attach matching model evidence to its moves. See
[the process contract](protocol.md) and [the inference contract](inference.md).

LangChain, LangGraph, Pi harnesses and custom agents can manage tools, planning and
memory internally. Route the final model selection through the organizer gateway.
It is a queued custom API, not an OpenAI-compatible chat-completions endpoint;
pointing a framework's usual provider URL at the socket is insufficient. Implement
an adapter around submit/poll/cancel, or invoke that adapter as the final node of
your workflow. LangChain supports composing ordinary callables with
[`RunnableLambda`](https://reference.langchain.com/python/langchain-core/runnables/base/RunnableLambda).
Pi and other interactive harnesses need a noninteractive process wrapper and a
model-provider adapter for this API. The SDK does not mandate a particular harness
version or supply a built-in provider integration.

Keep tool calls internal. The gateway accepts only `system`, `user`, and
`assistant` messages with string content; serialize tool results into those
messages. Model tool-call payloads, images and OpenAI `tools` fields are not
part of the gateway contract. Keep framework progress displays, tracing and logs
off stdout. Disable remote telemetry and services for the offline evaluation.

## Optional Python helpers

The supplied entry point is `python -m chess_sdk run --agent agent:choose`.
`choose(context)` runs in a worker thread while the main thread reads events.
It is a synchronous callback; an async framework can be invoked from that worker,
or you may replace the runner with your own event loop.

| Context member | Meaning |
|---|---|
| `initial` | Initialization envelope, own color, limits and captured harness config |
| `position` | Snapshot of the full current observation |
| `inference` | Scoped `InferenceClient` with submit/read/cancel/wait/generate |
| `cancel` | Thread event set when this analysis becomes obsolete |
| `check_cancelled()` | Raises `Cancelled` for obsolete work |
| `own_turn` | Whether this snapshot is your turn |
| `remaining_seconds` | Conservative local estimate of your observed clock balance |
| `last_response` | Latest action acknowledgement/rejection, or `None` |

Return `Decision.from_trace(completed_trace)` to preserve the selected move and
request ID, or `Decision(resign=True)` to resign. `Decision.from_trace` never
chooses a fallback legal move. Undecodable output produces an invalid move attempt
that the evaluator can reject and count; improve your prompt/correction logic.
A failed request raises `InferenceFailure`. Diagnose it; the stock starter does
not silently retry or select a substitute move.

`InferenceClient.generate(position, messages, cancel=..., timeout=..., **controls)`
submits once, polls to completion and cancels unfinished work when interrupted.
The timeout is your local waiting budget, not an extension of the chess clock.
The runner emits a decision only if its observation is still current and it is
your turn. It discards decisions computed for obsolete snapshots.

Long-running tools should regularly call `check_cancelled()` or inspect `cancel`.
Otherwise they can block new analysis and timely shutdown, even though the reader
continues receiving events. The organizer independently freezes the whole process
or container during suspension. Using the helper alone does not make an arbitrary
external subprocess cancellable; manage and terminate your own tool processes.

Module state or objects retained by your callback can hold memory for a game.
Each game starts a new process. `harness_config.ponder` enables off-turn callbacks
in the stock runner; it defaults to false. They may prepare analysis but do not
emit moves. Changing `harness_config` cannot override event clocks, model identity,
container limits or tournament rules.

## Your own process

Use any executable in the image's exec-form `ENTRYPOINT`. Keep stdin open, flush
each stdout event, and read continuously even while doing inference or tool work.
Keep action IDs unique, copy current game/attempt/version fields, and treat every
new position, suspension or game end as a cancellation boundary. After resume,
wait for the organizer's fresh position. Finish promptly on shutdown or EOF.

Install and capture framework dependencies during development. The official build
and running container cannot download them. Update the Dockerfile and vendored
assets for your language; Python's wheel preparation script is optional.
