import json
import threading
import time

import chess

import agent
from chess_sdk.runner import Context


class RecordingInference:
    def __init__(self):
        self.calls = []

    def generate(self, position, messages, **controls):
        # Exercise the actual prompt serialization and predicted-position legality.
        json.dumps(messages)
        self.calls.append((messages, controls))
        fen = controls.get("target_fen", position["fen"])
        moves = controls["candidates"]
        selected = moves[0] if moves else json.loads(messages[1]["content"])["candidates_in_order"][0]["uci"]
        assert isinstance(selected, str)
        assert chess.Move.from_uci(selected) in chess.Board(fen).legal_moves
        return {"status": "completed", "game": position["game_id"], "attempt": position["attempt_id"], "barrier": 0, "entry": "black-entry", "target_fen": fen, "selected_move": selected}


def context():
    return Context(
        {"colour": "black", "entry_id": "black-entry", "limits": {"output_tokens": 512}, "harness_config": {"candidate_index_only": True, "ponder_seconds": 0.25}},
        {"fen": chess.STARTING_FEN, "initial_fen": chess.STARTING_FEN, "moves": [], "side_to_move": "white", "clock": {"white": 180, "black": 180}, "game_id": "fixture", "attempt_id": "fixture-attempt", "barrier": 0},
        RecordingInference(), threading.Event(), time.monotonic(), stop_ponder=threading.Event(),
    )


def test_singleton_can_require_index_response():
    ctx = context()
    agent._request(ctx, ["e2e4"], (), "none", 16)
    messages, controls = ctx.inference.calls[0]
    assert controls["decoding"] == "candidate_index"
    assert controls["candidates"] == ["e2e4"]
    assert "zero-based integer" in messages[0]["content"]


def test_real_ponder_search_produces_serializable_legal_candidates():
    ctx = context()
    agent._ponder(ctx)
    assert ctx.inference.calls
    assert all(call[1].get("target_fen") for call in ctx.inference.calls)
