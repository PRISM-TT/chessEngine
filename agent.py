"""EDIT THIS FILE. Replace prompting, tools, memory or the entire harness as you prefer."""

import json

from chess_sdk import Decision


def choose(context):
    # Put your own search, retrieval, memory, LangChain/Pi orchestration, etc. here.
    # Keep CPU tools cancellable: call context.check_cancelled() inside long loops.
    messages = [
        {
            "role": "system",
            "content": "You play chess. Select the best legal move. Reply with exactly one UCI move, with no explanation or reasoning.",
        },
        {
            "role": "user",
            "content": json.dumps(
                {
                    "fen": context.position["fen"],
                    "legal_moves": context.position["legal_moves"],
                    "clock": context.position["clock"],
                    "last_rejection": context.last_response
                    if context.last_response and not context.last_response.get("accepted")
                    else None,
                }
            ),
        },
    ]
    # Actual clocks come from observations. Leave time to serialize and deliver the move.
    budget = max(0.05, context.remaining_seconds - 0.5) if context.own_turn else 120
    trace = context.inference.generate(
        context.position,
        messages,
        cancel=context.cancel,
        timeout=budget,
        max_tokens=min(96, context.initial["limits"]["output_tokens"]),
        temperature=0,
    )
    return Decision.from_trace(trace)
