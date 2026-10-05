# Organizer inference API

Every game supplies `CHESS_INFERENCE_SOCKET` and `CHESS_INFERENCE_TOKEN` in the
agent's environment. In official containers the socket is
`/run/inference/gateway.sock`. Connect using HTTP over that Unix domain socket,
with `Authorization: Bearer <token>` on every request. `http://gateway` is a
placeholder HTTP base URL when using a socket transport; it is not an external
hostname to contact. No TCP/network access is needed.

Credentials are scoped to your entry and game attempt. They do not authorize
operator actions, another team's trace, another game, or selecting a different
base/adapter. Do not log, capture or bake credentials into your repository/image.
The Python client supports `CHESS_INFERENCE_URL` for trusted TCP development only;
that is not the official container interface.

## Submit, poll, cancel

`POST /v1/inference` returns HTTP 202 and `{"request_id":"request-1"}`.
Its body is:

```json
{"game_id":"game-1","attempt_id":"attempt-1","position_version":0,"messages":[{"role":"system","content":"Choose one chess move. Reply with a single UCI move."},{"role":"user","content":"Current FEN and any tool results here."}],"max_tokens":64,"temperature":0,"top_p":1,"stop":[],"seed":null,"target_fen":null,"decoding":"uci","candidates":[]}
```

The first four fields are required. Omitted controls have the defaults above.
Identity fields come from the latest observation. Unsupported fields are rejected;
there is no `model`, `adapter`, `stream`, `tools` or chat-completions route in the
participant API. The captured entry determines model and adapter identity.

| Control | Accepted values |
|---|---|
| `messages` | 1–64 messages; roles `system`, `user`, `assistant`; string content, at most 65,536 characters each |
| `max_tokens` | Positive integer within initialization's output limit |
| `temperature` | Number between 0 and 2 inclusive |
| `top_p` | Number greater than 0 and at most 1 |
| `stop` | At most eight strings |
| `seed` | Null or integer from 0 to 2³²−1 |
| `target_fen` | Null for current board, or a valid hypothetical board FEN for pondering |
| `decoding` | `uci` or `candidate_index` |
| `candidates` | At most 256 strings; nonempty for candidate-index decoding |
| `reasoning_effort` | Optional `none`, `low`, `medium`, or `high` for llama.cpp-backed entries |

The serialized request also has a byte cap. Prompt tokens and prompt-plus-output
context must fit the organizer's published model-specific limits. Character or
word counts are not authoritative token counts. Backend token accounting enforces
these limits. Stay conservative and do not send full growing history unnecessarily.
One agent may have **one queued/running request** at a time. Normal queueing and
model computation consume your clock when it is your turn. Off-turn requests use
the same shared scheduler and limits.

`GET /v1/inference/request-1` returns HTTP 200 with a trace. States are `queued`,
`running`, `completed`, `failed`, `cancelled`. Poll at a reasonable interval
(the starter uses 30 ms). Only a completed trace supplies accepted move evidence.
A completed trace contains these relevant fields (additional timing fields may
also be present):

```json
{"id":"request-1","status":"completed","game":"game-1","attempt":"attempt-1","entry":"entry-white","version":0,"target_fen":"rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1","barrier":0,"to_move":true,"model_id":"approved-model-id","output":"e2e4","selected_move":"e2e4","finish_reason":"stop","usage":{"prompt_tokens":80,"completion_tokens":4}}
```

`version` records request admission; `target_fen` and `barrier` determine whether
that analysis is usable for the actual position. `to_move` says whether it was
your turn at admission. Pondered evidence can be used later only if the resulting
actual FEN, entry, attempt and barrier match. It is not permission to move before
your turn. Tokens/latency in the local fake fixture are estimates; real model
usage comes from the serving backend.

`DELETE /v1/inference/request-1` cancels unfinished work and returns HTTP 200
with `{"status":"cancelled"}`. Repeated cancellation is safe. Completed traces
are preserved; the delete acknowledgement does not rewrite their completed
status. Read if you need to know the actual final status.

## How the LLM selects a move

In `uci` mode the gateway decodes one unambiguous lowercase UCI token from model
text. A JSON object with a string `uci` field is also understood. Extra candidate
moves in the text make selection ambiguous. Do not turn the model's scores or
recommendations into a different final move in your code.

In `candidate_index` mode, submit your ordered `candidates` list, describe that
ordering in the prompt, and ask for a single **zero-based integer**. The model's
integer indexes the recorded list. The resulting `selected_move` must be legal
for the actual position. This lets your custom tools propose options while the
LLM makes the final choice. Missing, out-of-range or unparseable selections yield
`selected_move:null`; there is no automatic legal fallback.

The development gateway accepts `reasoning_effort` only for llama.cpp-backed
entries. Other backends should omit it and use their configured serving behavior.
The harness follows initialization's output-token limit; the requested allowance
includes both reasoning and the final selection and does not guarantee that a
selection is returned.

## Rejections and failures

HTTP 403 indicates credential/ownership errors. HTTP 409 covers stale versions,
closed admission, one-outstanding-request conflicts and other semantic
constraints. HTTP 422 is request-shape validation. Unknown request IDs currently return
409; unknown routes return 404. HTTP 413 indicates an oversized raw HTTP body.
The current gateway reports semantic request/output cap failures as 409;
tokenizer/context failures may appear in a terminal failed trace with
`failure_kind:"invalid_input"`. Correct the input, subject to your clock.

A new position can arrive while submission is in flight. Cancel the old analysis,
ignore its obsolete response, and use the fresh observation; never emit a move
for the old version. HTTP admission rejection itself is not a chess action.

Service failures trigger organizer recovery/suspension rather than an invented
fallback move. On `cancelled`, stop using the request. On `failed`, inspect
`reason` and `failure_kind`, keep logs on stderr, and respond to subsequent
organizer lifecycle events. A waiting timeout in your agent does not stop the
clock. The stock helper raises failures and leaves retry/correction policy to you.
