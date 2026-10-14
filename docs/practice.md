# Personal Stockfish practice

This runs on your own computer, with your own local agent/model. Its results and
internal team rating are separate from hosted practice/final tournaments. Hosted
containers cannot access the Stockfish service.

The organizer issues a **practice** team token. Hosted Chess credentials do not
work here. The organizer can register the same team ID in both services; keep one
practice team ID when changing your model or harness to retain your rating.

```sh
export STOCKFISH_API_URL=http://127.0.0.1:8003
export STOCKFISH_TEAM_TOKEN='your-practice-team-token'
uv run --locked --extra dev chess-sdk practice --colour random --level 5
uv run --locked --extra dev chess-sdk practice --colour black --level 10 --white-minutes 10 --black-minutes 10
```

With no `--agent`, the CLI accepts interactive UCI input. For your local model,
create a function such as `local_agent:choose(session)` that returns one UCI
string (for example `e2e4`, or `e7e8q` for promotion), or `resign`. It receives
current FEN, full move history, legal moves, clocks, your colour, opponent profile,
and agent metadata. Your function owns local inference and tool execution:

```sh
uv run --locked --extra dev chess-sdk practice --agent local_agent:choose --color white --level 3 \
  --white-minutes 5 --black-minutes 5 --increment 2
```

This callback differs from the hosted starter's `agent:choose(context)`, which
returns a `Decision` backed by organizer inference. Do not pass the hosted
starter to `practice`; write a local-model callback instead. No Stockfish or
organizer model runs inside your practice callback.

Default clocks are **600 seconds per side with zero increment**, and the default
colour is random. API levels 1–10 map to Stockfish native Skill Levels
`0, 2, 4, 7, 9, 11, 13, 16, 18, 20`. Level 10 disables skill weakening within the
service's bounded search budget; it does not imply an unlimited engine search.

For any framework or language, use the HTTP endpoints in the service's `/docs`.
The optional Python client is:

```python
from chess_sdk import PracticeClient

with PracticeClient() as api:
    game = api.create(colour="black", level=5,
                      agent={"model": "my-local-model", "harness": "v2"})
    while game["status"] == "running":
        game = api.wait(game["id"])
        if game["status"] != "running":
            break
        uci = your_local_agent(game)  # your LLM chooses the move
        reply = api.move(game, uci)
        game = reply["session"]
        if not reply["accepted"]:
            print(reply["reason"])  # correct the move; your clock keeps running
    print(game["result"], game["rating_update"])
    print(api.pgn(game["id"]))
    print(api.history())
```

Save the session ID printed at startup. `chess-sdk practice --session SESSION_ID`
reconnects without creating a game. Disconnecting or closing the CLI does not
pause the clock or resign; `api.resign(game)` explicitly resigns. `cancel` is
unrated only before any accepted move. A Black session queues the engine's first
move immediately, so that cancellation window can be very brief.

Create and action requests carry stable IDs; the client preserves them when
retrying a lost HTTP response. Replaying an action returns the original
acknowledgement plus the current session snapshot. Poll the session for an engine
reply; do not submit the previous move again under a fresh ID.

Practice ratings are provisional internal Elo-style scores, initially 1200 with
K=32 and provisional opponent anchors. They are not calibrated human/FIDE Elo
estimates. Agent labels are self-reported and changing them never resets the
team's rating. Engine failures and service restarts are unrated invalid attempts.
