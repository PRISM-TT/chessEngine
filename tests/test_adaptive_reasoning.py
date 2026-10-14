from types import SimpleNamespace

import chess
import pytest
from test_model_selection import context

import agent
from search import Candidate, SearchLine


@pytest.fixture(autouse=True)
def independent_latency_samples(monkeypatch):
    monkeypatch.setattr(agent, "_EFFORT_LATENCY", {"none": 0.8, "low": 1.5, "medium": 4.0, "high": 8.0})
    monkeypatch.setattr(agent, "_LATENCY_SAMPLES", {})


@pytest.mark.parametrize("clock,stability,gap,tactical,allowance,expected", [
    (600, 1, 20, True, 12, "high"),
    (100, 1, 20, False, 8, "medium"),
    (40, 1, 20, True, 4, "low"),
    (14, 1, 20, True, 12, "none"),
    (600, 4, 100, True, 12, "none"),
    (600, 1, 20, True, 3, "low"),
    (600, 1, 20, True, 1, "none"),
])
def test_effort_changes_with_clock_uncertainty_tactics_and_latency(clock, stability, gap, tactical, allowance, expected):
    effort, tokens = agent._effort(5, stability, gap, clock, 512, ["e2e4", "d2d4"],
                                  tactical=tactical, allowance=allowance)
    assert effort == expected
    assert tokens <= 512


def test_singletons_and_proven_mates_do_not_spend_thinking_tokens():
    assert agent._effort(8, 1, 0, 600, 512, ["e2e4"], tactical=True) == ("none", 16)
    assert agent._effort(8, 1, 0, 600, 512, ["e2e4", "d2d4"], mate=True) == ("none", 16)


def test_slow_observed_backend_downgrades_preferred_effort():
    agent._EFFORT_LATENCY.update(high=20, medium=12, low=2)
    assert agent._effort(5, 1, 20, 600, 512, ["e2e4", "d2d4"],
                         tactical=True, allowance=12)[0] == "low"


def test_candidate_window_is_wider_for_unstable_or_tactical_positions():
    line = SearchLine(5, "e2e4", 100, 20, (
        Candidate("e2e4", 100, ("e2e4",)), Candidate("d2d4", 80, ("d2d4",)),
        Candidate("g1f3", 40, ("g1f3",)), Candidate("b1c3", -10, ("b1c3",)),
    ), 3, 1000)
    legal = {m.uci() for m in chess.Board().legal_moves}
    assert agent._select_candidates(line, legal, enabled=True) == ["e2e4", "d2d4"]
    assert agent._select_candidates(line, legal, enabled=True, tactical=True) == ["e2e4", "d2d4", "g1f3"]
    assert agent._select_candidates(line, legal, enabled=False) == ["e2e4"]


def test_fresh_clock_overrides_an_earlier_high_effort_plan():
    ctx = context()
    ctx.position["clock"]["black"] = 5
    ctx.initial["inference"] = {"reasoning_efforts": ["none", "low", "medium", "high"], "answer_token_reserve": 32}
    line = SearchLine(5, "e2e4", 20, 0, (), 1, 1000)
    agent._request(ctx, ["e2e4", "d2d4"], (), "high", 256, analysis=line)
    controls = ctx.inference.calls[-1][1]
    assert "reasoning_effort" not in controls
    assert controls["reasoning_budget_tokens"] == 0
    assert controls["max_tokens"] == 16
    assert controls["timeout"] < 5


def test_bounded_reasoning_controls_are_negotiated_and_token_caps_respected():
    ctx = context()
    ctx.position["clock"]["black"] = 600
    ctx.initial["limits"]["output_tokens"] = 128
    ctx.initial["inference"] = {"reasoning_efforts": ["none", "low", "medium", "high"], "answer_token_reserve": 32}
    agent._request(ctx, ["e2e4", "d2d4"], (), "medium", 256)
    controls = ctx.inference.calls[-1][1]
    assert controls["max_tokens"] == 128
    assert controls["reasoning_budget_tokens"] == 96
    ctx.initial["inference"] = {}
    agent._request(ctx, ["e2e4", "d2d4"], (), "low", 64)
    assert "reasoning_effort" not in ctx.inference.calls[-1][1]


def test_ponder_cache_key_matches_the_predicted_actual_position():
    board = chess.Board()
    board.push_uci("e2e4")
    position = {"game_id": "g", "attempt_id": "a", "barrier": 0, "fen": board.fen()}
    key = agent._cache_key(position, ["e2e4"])
    trace = {"status": "completed", "selected_move": "e7e5", "target_fen": board.fen()}
    agent._remember(key, trace, "e7e5", {"e7e5"})
    try:
        assert agent._PONDERED[key] is trace
        assert key[3] == trace["target_fen"]
    finally:
        agent._PONDERED.pop(key, None)


def test_emergency_allowance_keeps_time_for_a_no_thinking_answer():
    ctx = SimpleNamespace(remaining_seconds=2, position={"fen": chess.STARTING_FEN})
    assert 0.5 <= agent._inference_allowance(ctx) <= 1.8
