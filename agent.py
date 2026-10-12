"""Adaptive chess harness; all final move choices carry organizer inference evidence."""

from __future__ import annotations

import json
import sys
import threading
import time
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor

import chess

from chess_sdk import Decision
from search import NativeSearch, SearchLine

_PONDERED: OrderedDict[tuple, dict] = OrderedDict()
_CACHE_LOCK = threading.Lock()
_EFFORT_LATENCY = {"none": 0.8, "low": 1.5, "medium": 4.0, "high": 8.0}


def _latency_estimate(effort):
    return _EFFORT_LATENCY.get(effort, 2.0)


def _cache_key(position, history):
    return (
        position["game_id"],
        position["attempt_id"],
        position["barrier"],
        position["fen"],
        tuple(history),
    )


def _remember(key, trace, uci, legal):
    if (
        trace.get("status") != "completed"
        or trace.get("selected_move") != uci
        or uci not in legal
        or trace.get("target_fen") is None
    ):
        return
    with _CACHE_LOCK:
        _PONDERED[key] = trace
        _PONDERED.move_to_end(key)
        while len(_PONDERED) > 12:
            _PONDERED.popitem(last=False)


def _trace_valid(trace, position, legal, entry_id):
    return bool(
        trace
        and trace.get("status") == "completed"
        and trace.get("game") == position["game_id"]
        and trace.get("attempt") == position["attempt_id"]
        and trace.get("barrier") == position["barrier"]
        and trace.get("target_fen") == position["fen"]
        and trace.get("entry") == entry_id
        and trace.get("selected_move") in legal
    )


def _prune_cache(position):
    attempt = position["attempt_id"]
    barrier = position["barrier"]
    game = position["game_id"]
    with _CACHE_LOCK:
        for key in list(_PONDERED):
            if key[:3] != (game, attempt, barrier):
                del _PONDERED[key]


def _history(position):
    return list(position.get("moves", ()))


def _clock_budget(context, tactical):
    position = context.position
    clock = context.remaining_seconds
    try:
        fullmove = int(position["fen"].split()[5])
    except (IndexError, ValueError):
        fullmove = 1
    horizon = min(50, max(20, 60 - fullmove))
    scale = min(1.0, max(0.05, clock / 600.0))
    start = 19.0 if tactical else 11.0 if fullmove > 15 else 6.0
    target = min(25.0, start * scale, clock / horizon * 0.8, max(0.05, clock - 1.0))
    if clock < 60:
        target = min(target, max(0.1, clock / horizon * 0.55))
    if clock < 15:
        target = min(target, max(0.05, clock - 0.2))
    return max(0.05, target)


def _is_tactical(position):
    # The search still supplies the decision; this only selects its time envelope.
    fen = position["fen"]
    board = chess.Board(fen)
    return board.is_check() or any(board.is_capture(m) or m.promotion for m in board.legal_moves)


def _effort(depth, stability, gap, clock, max_output, multi, *, forced=False, mate=False):
    if forced or mate or clock < 15 or stability >= 3 and gap >= 80:
        return "none", min(16, max_output)
    if stability < 2 and depth >= 3 and max_output >= 256 and clock >= 120:
        return "high", min(256, max_output)
    if stability < 2 and depth >= 2 and max_output >= 128 and clock >= 60:
        return "medium", min(128, max_output)
    return "low", min(64, max_output)


def _format_prompt(position, candidates, lines, *, off_turn=False, candidate_index=False):
    scored = []
    for candidate in candidates:
        detail = next((line for line in lines if line.uci == candidate), None)
        scored.append(
            {
                "uci": candidate,
                "score_cp": detail.score if detail else None,
                "pv": list(detail.pv[:8]) if detail else [],
            }
        )
    return [
        {
            "role": "system",
            "content": (
                (
                    "Select the only candidate move. Reply with exactly its UCI move "
                    "and no other text."
                    if len(candidates) == 1 and not candidate_index
                    else "Select the best chess move from the ordered candidate list. "
                    "Reply with exactly one zero-based integer index and no other text."
                )
            ),
        },
        {
            "role": "user",
            "content": json.dumps(
                {
                    "position_fen": position["fen"],
                    "side_to_move": position.get("side_to_move"),
                    "candidates_in_order": scored,
                    "off_turn_analysis": off_turn,
                },
                separators=(",", ":"),
            ),
        },
    ]


def _request(
    context, candidates, lines, effort, output_tokens, *, target_fen=None, off_turn=False,
    display_position=None, candidate_index=False,
):
    position = context.position
    max_output = int(context.initial["limits"]["output_tokens"])
    candidate_index = candidate_index or context.initial.get("harness_config", {}).get("candidate_index_only", False)
    singleton = len(candidates) == 1 and not candidate_index
    controls = {
        "max_tokens": max(1, min(output_tokens, max_output)),
        "temperature": 0,
        "decoding": "uci" if singleton else "candidate_index",
        "candidates": [] if singleton else list(candidates),
    }
    config = context.initial.get("harness_config", {})
    if config.get("reasoning_controls", True):
        controls["reasoning_effort"] = effort
    if target_fen:
        controls["target_fen"] = target_fen
    allowance = context.remaining_seconds if context.own_turn else 120.0
    started = time.monotonic()
    trace = context.inference.generate(
        position,
        _format_prompt(
            display_position or position,
            candidates,
            lines,
            off_turn=off_turn,
            candidate_index=candidate_index,
        ),
        cancel=context.cancel,
        timeout=max(0.05, allowance - (0.75 if context.own_turn else 0.0)),
        **controls,
    )
    observed = time.monotonic() - started
    _EFFORT_LATENCY[effort] = max(_latency_estimate(effort), observed * 1.25)
    # Completed raw output and usage remain in the gateway's immutable trace.
    return trace


def _search(context, budget_seconds, max_depth=32):
    position = context.position
    search = NativeSearch(
        initial_fen=position["initial_fen"],
        moves=_history(position),
        target_fen=position["fen"],
        budget_ms=max(1, round(budget_seconds * 1000)),
        max_depth=max_depth,
        cancel=context.cancel,
    )
    latest = None
    for line in search.lines():
        latest = line
        yield line
    return latest


def _ponder(context):
    position = context.position
    history = _history(position)
    board = chess.Board(position["fen"])
    current_legal = {move.uci() for move in board.legal_moves}
    # The predicted opponent replies are the top three lines of the native search.
    budget = min(8.0, max(0.25, context.initial.get("harness_config", {}).get("ponder_seconds", 4.0)))
    lines = list(_search(context, budget, max_depth=20))
    if context.cancel.is_set() or not lines:
        return None
    reply_line = lines[-1]
    opponent_replies = [candidate.uci for candidate in reply_line.candidates[:3] if candidate.uci in current_legal]
    for opponent_reply in opponent_replies:
        context.check_cancelled()
        next_board = chess.Board(position["fen"])
        move = chess.Move.from_uci(opponent_reply)
        if move not in next_board.legal_moves:
            continue
        next_board.push(move)
        target = next_board.fen()
        next_legal = [candidate.uci() for candidate in next_board.legal_moves]
        if not next_legal:
            continue
        # Evaluate candidate replies in the hypothetical resulting position.
        hypothetical = dict(position)
        hypothetical["fen"] = target
        hypothetical["moves"] = history + [opponent_reply]
        native = NativeSearch(
            initial_fen=position["initial_fen"],
            moves=history + [opponent_reply],
            target_fen=target,
            budget_ms=400,
            max_depth=6,
            cancel=context.cancel,
        )
        deeper_lines = list(native.lines())
        best = deeper_lines[-1] if deeper_lines else None
        candidates = [best.best] if best and best.best in next_legal else [next_legal[0]]
        # Keep native deterministic output order and compare more options only when enabled.
        if context.initial.get("harness_config", {}).get("adaptive_candidate_reasoning", False) and best:
            candidates = [c.uci for c in best.candidates if c.uci in next_legal][:3] or candidates
        if best:
            effort, tokens = _effort(best.depth, best.stable_depths, best.gap, 120.0,
                                     int(context.initial["limits"]["output_tokens"]), candidates,
                                     forced=len(next_legal) == 1, mate=best.score >= 29000)
        else:
            effort, tokens = "none", min(16, int(context.initial["limits"]["output_tokens"]))
        context.active_ponder = (target, tuple(history + [opponent_reply]))
        try:
            trace = _request(
                context,
                candidates,
                best.candidates if best else (),
                effort,
                tokens,
                target_fen=target,
                off_turn=True,
                display_position=hypothetical,
            )
        finally:
            context.active_ponder = None
        key = _cache_key(position, history + [opponent_reply])
        _remember(key, trace, trace.get("selected_move"), set(next_legal))
        if context.stop_ponder and context.stop_ponder.is_set():
            return None
    return None


def choose(context):
    position = context.position
    _prune_cache(position)
    history = _history(position)
    board = chess.Board(position["fen"])
    legal = {move.uci() for move in board.legal_moves}
    if not legal:
        raise ValueError("Organizer marked a terminal chess position as running")

    if not context.own_turn:
        if context.initial.get("harness_config", {}).get("ponder", False):
            return _ponder(context)
        return None

    key = _cache_key(position, history)
    with _CACHE_LOCK:
        trace = _PONDERED.pop(key, None)
    if _trace_valid(trace, position, legal, context.initial["entry_id"]):
        return Decision.from_trace(trace)

    max_output = int(context.initial["limits"]["output_tokens"])
    remaining = context.remaining_seconds
    if len(legal) == 1:
        forced_move = next(iter(legal))
        trace = _request(context, [forced_move], (), "none", min(16, max_output))
        if _trace_valid(trace, position, legal, context.initial["entry_id"]):
            return Decision.from_trace(trace)
        raise RuntimeError("The model did not complete the forced legal selection")

    tactical = _is_tactical(position)
    budget = _clock_budget(context, tactical)
    max_depth = 10 if remaining < 60 else 32
    if remaining < 15:
        budget, max_depth = min(budget, max(0.05, remaining - 0.2)), 4

    # Search and early model-backed safety selection run concurrently after depth one.
    future: Future | None = None
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="chess-inference")
    latest: SearchLine | None = None
    all_lines: list[SearchLine] = []
    try:
        for line in _search(context, budget, max_depth):
            latest = line
            all_lines.append(line)
            if future is None:
                candidates = [line.best]
                effort, tokens = _effort(
                    line.depth, line.stable_depths, line.gap, remaining, max_output, candidates,
                    forced=len(legal) == 1, mate=line.score >= 29000,
                )
                if remaining <= _latency_estimate(effort) + 0.75:
                    effort, tokens = "none", min(16, max_output)
                future = pool.submit(
                    _request,
                    context,
                    candidates,
                    line.candidates,
                    effort,
                    tokens,
                    candidate_index=line.score >= 29000,
                )
            if context.cancel.is_set():
                raise RuntimeError("Position was superseded during search")
    except Exception:
        if context.cancel.is_set():
            if future:
                future.cancel()
            raise
        raise
    finally:
        # Do not block for a completed depth's unused inference task after a correction.
        if context.cancel.is_set():
            pool.shutdown(wait=False, cancel_futures=True)

    if latest is None:
        # Emergency search fallback still requires a completed model selection.
        emergency_candidates = list(position["legal_moves"])
        if not emergency_candidates or context.remaining_seconds <= 0.8:
            pool.shutdown(wait=False, cancel_futures=True)
            raise RuntimeError("Native search produced no completed depth before the clock deadline")
        trace = _request(
            context,
            emergency_candidates,
            (),
            "none",
            min(16, max_output),
        )
        pool.shutdown(wait=False, cancel_futures=True)
        if _trace_valid(trace, position, legal, context.initial["entry_id"]):
            return Decision.from_trace(trace)
        raise RuntimeError("The model did not complete an emergency legal selection")

    candidate_reasoning = bool(
        context.initial.get("harness_config", {}).get("adaptive_candidate_reasoning", False)
    )
    if candidate_reasoning and latest.gap <= 30:
        candidates = [candidate.uci for candidate in latest.candidates if latest.score - candidate.score <= 30][:3]
    else:
        # Keep singleton confirmation as the default until paired results support candidates.
        candidates = [latest.best]

    if future is None:
        effort, tokens = _effort(
            latest.depth, latest.stable_depths, latest.gap, remaining, max_output, candidates,
            forced=len(legal) == 1, mate=latest.score >= 29000,
        )
        future = pool.submit(
            _request,
            context,
            candidates,
            latest.candidates,
            effort,
            tokens,
            candidate_index=latest.score >= 29000,
        )
    else:
        # The early request may reference a shallower move. Preserve it as a valid decision;
        # issue a later selection only after it completes and only if time remains.
        pass

    def get_valid(future_obj, deadline):
        while not future_obj.done() and context.remaining_seconds > 0.8 and time.monotonic() < deadline:
            context.check_cancelled()
            time.sleep(0.01)
        if not future_obj.done():
            return None
        context.check_cancelled()
        try:
            candidate_trace = future_obj.result()
        except Exception as exc:
            print(f"inference request failed: {exc}", file=sys.stderr, flush=True)
            return None
        if (
            candidate_trace.get("status") == "completed"
            and candidate_trace.get("game") == position["game_id"]
            and candidate_trace.get("attempt") == position["attempt_id"]
            and candidate_trace.get("entry") == context.initial["entry_id"]
            and candidate_trace.get("barrier") == position["barrier"]
            and candidate_trace.get("target_fen") == position["fen"]
            and candidate_trace.get("selected_move") in legal
        ):
            return candidate_trace
        return None

    deadline = time.monotonic() + max(0.05, context.remaining_seconds - 0.6)
    trace = get_valid(future, deadline)
    desired_matches = trace and trace.get("selected_move") == latest.best and len(candidates) == 1
    needs_updated_selection = (
        trace
        and not desired_matches
        and (latest.best != trace.get("selected_move") or len(candidates) > 1)
    )
    if needs_updated_selection and context.remaining_seconds > _latency_estimate(
        _effort(latest.depth, latest.stable_depths, latest.gap, remaining, max_output, candidates)[0]
    ) + 0.75:
        # Replace earlier evidence only with another completed model selection.
        effort, tokens = _effort(
            latest.depth, latest.stable_depths, latest.gap, remaining, max_output, candidates,
            forced=len(legal) == 1, mate=latest.score >= 29000,
        )
        next_future = pool.submit(
            _request,
            context,
            candidates,
            latest.candidates,
            effort,
            tokens,
            candidate_index=latest.score >= 29000,
        )
        newer = get_valid(next_future, deadline)
        if newer:
            trace = newer
    pool.shutdown(wait=False, cancel_futures=True)
    if trace:
        context.check_cancelled()
        return Decision.from_trace(trace)

    # If early output was truncated/invalid, use the remaining clock for a minimal selection.
    if future.done() and context.remaining_seconds > 1.1:
        trace = _request(
            context,
            [latest.best],
            latest.candidates,
            "none",
            min(16, max_output),
            candidate_index=latest.score >= 29000,
        )
        if (
            _trace_valid(trace, position, legal, context.initial["entry_id"])
            and trace.get("selected_move") == latest.best
        ):
            return Decision.from_trace(trace)
    raise RuntimeError("No completed valid model selection before the clock deadline")
