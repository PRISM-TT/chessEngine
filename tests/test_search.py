import chess
import pytest

from search import NativeSearch, native_legal_moves


@pytest.mark.parametrize(
    "fen,moves",
    [
        (chess.STARTING_FEN, []),
        ("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1", []),
        ("k7/8/8/3pP3/8/8/8/4K3 w - d6 0 1", []),
        ("7k/P7/8/8/8/8/8/7K w - - 0 1", []),
        (chess.STARTING_FEN, ["e2e4"]),
        (chess.STARTING_FEN, ["e2e4", "c7c5", "g1f3", "d7d6"]),
        (chess.STARTING_FEN, ["g1f3", "g8f6", "f3g1", "f6g8"]),
    ],
)
def test_native_legal_move_generation_matches_python_chess(fen, moves):
    board = chess.Board(fen)
    for move in moves:
        board.push_uci(move)
    native = set(native_legal_moves(fen, moves, board.fen()))
    expected = {move.uci() for move in board.legal_moves}
    assert native == expected


def test_native_movegen_handles_castling_en_passant_and_underpromotion():
    castle_fen = "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1"
    castle = set(native_legal_moves(castle_fen, [], castle_fen))
    assert {"e1g1", "e1c1"} <= castle

    ep_fen = "k7/8/8/3pP3/8/8/8/4K3 w - d6 0 1"
    assert "e5d6" in native_legal_moves(ep_fen, [], ep_fen)

    promotion_fen = "7k/P7/8/8/8/8/8/7K w - - 0 1"
    promotion = set(native_legal_moves(promotion_fen, [], promotion_fen))
    assert {"a7a8q", "a7a8r", "a7a8b", "a7a8n"} <= promotion


def test_native_search_reports_only_legal_scored_candidates():
    board = chess.Board()
    search = NativeSearch(
        initial_fen=board.fen(),
        moves=[],
        target_fen=board.fen(),
        budget_ms=250,
        max_depth=3,
    )
    lines = list(search.lines())
    assert lines
    for line in lines:
        assert line.best in {move.uci() for move in board.legal_moves}
        assert 1 <= len(line.candidates) <= 3
        assert line.candidates[0].uci == line.best
        assert line.gap >= 0
