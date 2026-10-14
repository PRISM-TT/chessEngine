"""Regression for full-game stalls after short inference deadlines expire."""

import pytest
from test_model_selection import context

import agent
from search import SearchLine


@pytest.fixture(autouse=True)
def independent_latency_samples(monkeypatch):
    monkeypatch.setattr(agent, "_EFFORT_LATENCY", {"none": 0.8, "low": 1.5, "medium": 4.0, "high": 8.0})
    monkeypatch.setattr(agent, "_LATENCY_SAMPLES", {})


def test_safety_retry_fits_observed_latency_and_remaining_clock():
    ctx = context()
    ctx.initial["colour"] = "white"
    ctx.position["clock"]["white"] = 180
    agent._EFFORT_LATENCY["none"] = 2.5
    agent._request(ctx, ["e2e4"], (), "none", 64, recovery=True)
    assert ctx.inference.calls[-1][1]["timeout"] >= 3.25
    assert ctx.inference.calls[-1][1]["timeout"] < ctx.remaining_seconds
    ctx.position["clock"]["white"] = 2
    agent._request(ctx, ["e2e4"], (), "none", 64, recovery=True)
    assert 0 < ctx.inference.calls[-1][1]["timeout"] < 2


def test_recovery_retries_a_timeout_and_requires_current_model_evidence(monkeypatch):
    ctx = context()
    ctx.initial["colour"] = "white"
    original = ctx.inference.generate
    calls = []

    def delayed(position, messages, **controls):
        calls.append(controls)
        if len(calls) == 1:
            raise TimeoutError("Admission and polling exceeded the initial deadline")
        return original(position, messages, **controls)

    monkeypatch.setattr(ctx.inference, "generate", delayed)
    trace = agent._recover_selection(ctx, ["e2e4"], (), 512)
    assert trace["selected_move"] == "e2e4"
    assert len(calls) == 2
    assert all(call["candidates"] == ["e2e4"] for call in calls)
    assert calls[1]["timeout"] >= calls[0]["timeout"]


def test_turn_recovers_after_early_request_and_first_safety_retry_timeout(monkeypatch):
    ctx = context()
    ctx.initial["colour"] = "white"
    line = SearchLine(1, "e2e4", 20, 0, (), 1, 100)
    monkeypatch.setattr(agent, "_search", lambda *args: iter([line]))
    original = ctx.inference.generate
    calls = []

    def delayed(position, messages, **controls):
        calls.append(controls)
        if len(calls) <= 2:
            raise TimeoutError("Transient request timeout")
        return original(position, messages, **controls) | {"id": "recovered-model-request"}

    monkeypatch.setattr(ctx.inference, "generate", delayed)
    decision = agent.choose(ctx)
    assert decision.uci == "e2e4"
    assert decision.request_id == "recovered-model-request"
    assert len(calls) == 3
    assert calls[-1]["timeout"] >= 1.5


def test_exhausted_safety_attempts_remain_retryable_by_the_runner(monkeypatch):
    ctx = context()
    ctx.initial["colour"] = "white"
    def timeout(*args, **kwargs):
        raise TimeoutError("Transient backend wait")
    monkeypatch.setattr(ctx.inference, "generate", timeout)
    with pytest.raises(TimeoutError, match="clock-bounded recovery"):
        agent._recover_selection(ctx, ["e2e4"], (), 512)
    assert ctx.remaining_seconds > 1
