#include "chess.hpp"

#include <algorithm>
#include <array>
#include <chrono>
#include <cstdint>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>

using namespace chess;
using Clock = std::chrono::steady_clock;
constexpr int INF = 32000;
constexpr int MATE = 30000;

struct TTEntry {
    std::uint64_t key = 0;
    std::uint16_t move = 0;
    std::int16_t score = 0;
    std::int8_t depth = -1;
    std::uint8_t bound = 0; // 1 exact, 2 lower, 3 upper
};

std::string comparable_fen(const Board& board) {
    const std::string fen = board.getFen();
    auto fields = utils::splitString(fen, ' ');
    if (fields.size() < 6) return fen;
    if (fields[3] != "-") {
        Movelist legal;
        movegen::legalmoves(legal, board);
        const bool has_legal_ep = std::any_of(legal.begin(), legal.end(), [](const Move& move) {
            return move.typeOf() == Move::ENPASSANT;
        });
        if (!has_legal_ep) fields[3] = "-";
    }
    std::string result;
    for (std::size_t i = 0; i < fields.size(); ++i) {
        if (i) result += ' ';
        result += fields[i];
    }
    return result;
}

class Search {
public:
    explicit Search(int ms) : deadline_(Clock::now() + std::chrono::milliseconds(std::max(1, ms))) {
        tt_.resize((32U * 1024U * 1024U) / sizeof(TTEntry));
    }

    bool stop() {
        if ((nodes_ & 2047U) == 0 && Clock::now() >= deadline_) stopped_ = true;
        return stopped_;
    }

    int evaluate(const Board& b) {
        static constexpr int value[] = {100, 320, 335, 500, 950, 0};
        int score = 0, phase = 0;
        int pawns[2][8]{};
        int material_nonpawn = 0;
        for (int i = 0; i < 64; ++i) {
            const Square sq(i);
            const Piece p = b.at(sq);
            if (p == Piece::NONE) continue;
            const int side = static_cast<int>(p.color());
            const int sign = side == 0 ? 1 : -1;
            const int type = static_cast<int>(p.type());
            score += sign * value[type];
            if (type != static_cast<int>(PieceType::PAWN) && type != static_cast<int>(PieceType::KING))
                material_nonpawn += value[type];
            if (type == static_cast<int>(PieceType::PAWN)) {
                pawns[side][static_cast<int>(sq.file())]++;
                int advance = side == 0 ? static_cast<int>(sq.rank()) : 7 - static_cast<int>(sq.rank());
                score += sign * advance * 7;
            }
            const int f = static_cast<int>(sq.file()), r = static_cast<int>(sq.rank());
            const int center = 6 - std::abs(2 * f - 7) - std::abs(2 * r - 7);
            if (type == static_cast<int>(PieceType::KNIGHT) || type == static_cast<int>(PieceType::BISHOP))
                score += sign * center * (type == static_cast<int>(PieceType::KNIGHT) ? 4 : 2);
            if ((type == static_cast<int>(PieceType::KNIGHT) || type == static_cast<int>(PieceType::BISHOP)) &&
                ((side == 0 && r == 0) || (side == 1 && r == 7))) score -= sign * 14;
            if (type == static_cast<int>(PieceType::ROOK)) phase++;
            if (type == static_cast<int>(PieceType::QUEEN)) phase += 2;
            if (type == static_cast<int>(PieceType::KNIGHT) || type == static_cast<int>(PieceType::BISHOP)) phase++;

            Bitboard attacks_bb;
            switch (type) {
                case static_cast<int>(PieceType::PAWN): attacks_bb = attacks::pawn(p.color(), sq); break;
                case static_cast<int>(PieceType::KNIGHT): attacks_bb = attacks::knight(sq); break;
                case static_cast<int>(PieceType::BISHOP): attacks_bb = attacks::bishop(sq, b.occ()); break;
                case static_cast<int>(PieceType::ROOK): attacks_bb = attacks::rook(sq, b.occ()); break;
                case static_cast<int>(PieceType::QUEEN): attacks_bb = attacks::queen(sq, b.occ()); break;
                case static_cast<int>(PieceType::KING): attacks_bb = attacks::king(sq); break;
                default: attacks_bb = Bitboard(0); break;
            }
            const Bitboard own = side == 0 ? b.us(Color::WHITE) : b.us(Color::BLACK);
            score += sign * (static_cast<int>((attacks_bb & ~own).count()) * 2);
        }
        for (int side = 0; side < 2; ++side) {
            const int sign = side == 0 ? 1 : -1;
            for (int f = 0; f < 8; ++f) {
                if (pawns[side][f] > 1) score -= sign * 14 * (pawns[side][f] - 1);
                if (pawns[side][f] && (f == 0 || pawns[side][f - 1] == 0) && (f == 7 || pawns[side][f + 1] == 0))
                    score -= sign * 12 * pawns[side][f];
            }
            const Square king = b.kingSq(Color(side));
            if (king.is_valid()) {
                const int kf = static_cast<int>(king.file()), kr = static_cast<int>(king.rank());
                if (phase > 4) {
                    int shield = 0;
                    const int forward = side == 0 ? 1 : -1;
                    for (int df = -1; df <= 1; ++df) {
                        const int nf = kf + df, nr = kr + forward;
                        if (nf >= 0 && nf < 8 && nr >= 0 && nr < 8) {
                            Piece p = b.at(Square(File(nf), Rank(nr)));
                            if (p.type() == PieceType::PAWN && p.color() == Color(side)) shield++;
                        }
                    }
                    score += sign * shield * 11;
                    if (b.isAttacked(king, ~Color(side))) score -= sign * 24;
                } else {
                    const int center = 6 - std::abs(2 * kf - 7) - std::abs(2 * kr - 7);
                    score += sign * center * (phase <= 2 ? 5 : 2);
                }
            }
        }
        (void)material_nonpawn;
        return b.sideToMove() == Color::WHITE ? score : -score;
    }

    int qsearch(Board& b, int alpha, int beta, int ply) {
        ++nodes_;
        if (stop()) return evaluate(b);
        Movelist moves;
        movegen::legalmoves(moves, b);
        if (moves.empty()) return b.inCheck() ? -MATE + ply : 0;
        if (b.isHalfMoveDraw() || b.isRepetition() || b.isInsufficientMaterial()) return 0;
        const bool check = b.inCheck();
        int stand = check ? -INF : evaluate(b);
        if (!check) {
            if (stand >= beta) return stand;
            alpha = std::max(alpha, stand);
        }
        order(b, moves, Move::NO_MOVE);
        for (const Move m : moves) {
            if (!check && b.at(m.to()) == Piece::NONE && m.typeOf() != Move::ENPASSANT && m.typeOf() != Move::PROMOTION) continue;
            b.makeMove(m);
            int score = -qsearch(b, -beta, -alpha, ply + 1);
            b.unmakeMove(m);
            if (stopped_) return alpha;
            if (score >= beta) return score;
            alpha = std::max(alpha, score);
        }
        return check && stand == -INF ? -MATE + ply : alpha;
    }

    int search(Board& b, int depth, int alpha, int beta, int ply, std::vector<Move>& pv) {
        ++nodes_;
        if (stop()) return evaluate(b);
        Movelist moves;
        movegen::legalmoves(moves, b);
        if (moves.empty()) return b.inCheck() ? -MATE + ply : 0;
        if (b.isHalfMoveDraw() || b.isRepetition() || b.isInsufficientMaterial()) return 0;
        if (depth <= 0) return qsearch(b, alpha, beta, ply);
        const int original_alpha = alpha;
        TTEntry& entry = tt_[b.hash() % tt_.size()];
        Move tt_move = Move::NO_MOVE;
        if (entry.key == b.hash()) {
            tt_move = Move(entry.move);
            const int tscore = entry.score > MATE - 1000 ? entry.score - ply : entry.score < -MATE + 1000 ? entry.score + ply : entry.score;
            if (entry.depth >= depth) {
                if (entry.bound == 1) return tscore;
                if (entry.bound == 2 && tscore >= beta) return tscore;
                if (entry.bound == 3 && tscore <= alpha) return tscore;
            }
        }
        order(b, moves, tt_move);
        int best = -INF;
        Move best_move = Move::NO_MOVE;
        for (const Move m : moves) {
            b.makeMove(m);
            std::vector<Move> child;
            int score = -search(b, depth - 1, -beta, -alpha, ply + 1, child);
            b.unmakeMove(m);
            if (stopped_) return alpha;
            if (score > best) {
                best = score; best_move = m;
                pv.clear(); pv.push_back(m); pv.insert(pv.end(), child.begin(), child.end());
            }
            alpha = std::max(alpha, score);
            if (alpha >= beta) break;
        }
        entry.key = b.hash(); entry.move = best_move.move(); entry.depth = static_cast<std::int8_t>(depth);
        entry.score = static_cast<std::int16_t>(best > MATE - 1000 ? best + ply : best < -MATE + 1000 ? best - ply : best);
        entry.bound = best <= original_alpha ? 3 : best >= beta ? 2 : 1;
        return best;
    }

    void order(Board& b, Movelist& moves, Move tt_move) {
        for (Move& m : moves) {
            int s = (m == tt_move && tt_move != Move::NO_MOVE) ? 1000000 : 0;
            const Piece captured = b.at(m.to());
            if (captured != Piece::NONE) s += 10000 + static_cast<int>(captured.type()) * 100 - static_cast<int>(b.at(m.from()).type());
            if (m.typeOf() == Move::ENPASSANT) s += 10100;
            if (m.typeOf() == Move::PROMOTION) s += 15000 + static_cast<int>(m.promotionType()) * 10;
            m.setScore(static_cast<std::int16_t>(std::min(s, 30000)));
        }
        std::stable_sort(moves.begin(), moves.end(), [](const Move& a, const Move& b) { return a.score() > b.score(); });
    }

    std::uint64_t nodes() const { return nodes_; }
    bool stopped() const { return stopped_; }
private:
    std::vector<TTEntry> tt_;
    Clock::time_point deadline_;
    std::uint64_t nodes_ = 0;
    bool stopped_ = false;
};

int main(int argc, char** argv) {
    std::string input;
    if (!std::getline(std::cin, input)) return 2;
    std::vector<std::string> fields;
    std::stringstream ss(input);
    for (std::string part; std::getline(ss, part, '\t');) fields.push_back(part);
    if (fields.size() != 5) return 2;
    Board board(fields[0]);
    std::stringstream hs(fields[1]);
    for (std::string token; std::getline(hs, token, ',');) {
        if (token.empty()) continue;
        Move m = uci::uciToMove(board, token);
        if (m == Move::NO_MOVE || !board.isLegal(m)) return 3;
        board.makeMove(m);
    }
    Board observed(fields[2]);
    if (comparable_fen(board) != comparable_fen(observed)) return 4;
    Movelist legal;
    movegen::legalmoves(legal, board);
    if (argc > 1 && std::string(argv[1]) == "--legal") {
        for (int i = 0; i < legal.size(); ++i) {
            if (i) std::cout << ' ';
            std::cout << uci::moveToUci(legal.at(i));
        }
        std::cout << '\n';
        return 0;
    }
    const int budget_ms = std::max(1, std::stoi(fields[3]));
    const int max_depth = std::clamp(std::stoi(fields[4]), 1, 64);
    Search engine(budget_ms);
    if (legal.empty()) { std::cout << "terminal\n" << std::flush; return 0; }
    auto opponent_has_mate = [&board](Move move) {
        board.makeMove(move);
        Movelist replies;
        movegen::legalmoves(replies, board);
        bool mate = false;
        for (const Move reply : replies) {
            board.makeMove(reply);
            Movelist final_moves;
            movegen::legalmoves(final_moves, board);
            mate = final_moves.empty() && board.inCheck();
            board.unmakeMove(reply);
            if (mate) break;
        }
        board.unmakeMove(move);
        return mate;
    };
    std::vector<Move> safe_moves;
    for (const Move move : legal) if (!opponent_has_mate(move)) safe_moves.push_back(move);
    if (!safe_moves.empty()) {
        Movelist filtered;
        for (const Move move : safe_moves) filtered.add(move);
        legal = std::move(filtered);
    }
    for (Move m : legal) {
        board.makeMove(m);
        Movelist replies; movegen::legalmoves(replies, board);
        const bool mate = replies.empty() && board.inCheck();
        board.unmakeMove(m);
        if (mate) {
            const std::string uci_move = uci::moveToUci(m);
            std::cout << "1\t" << uci_move << "\t29999\t32000\t"
                      << uci_move << ":29999:" << uci_move << "\t1\t0\n" << std::flush;
            return 0;
        }
    }
    struct RootLine { Move move; int score; std::vector<Move> pv; };
    Move previous = Move::NO_MOVE;
    int stable = 0;
    for (int depth = 1; depth <= max_depth && !engine.stopped(); ++depth) {
        std::vector<RootLine> lines;
        for (const Move m : legal) {
            if (engine.stopped()) break;
            board.makeMove(m);
            std::vector<Move> child;
            int score = -engine.search(board, depth - 1, -INF, INF, 1, child);
            board.unmakeMove(m);
            if (engine.stopped()) break;
            std::vector<Move> pv{m};
            pv.insert(pv.end(), child.begin(), child.end());
            lines.push_back({m, score, std::move(pv)});
        }
        if (lines.size() != static_cast<std::size_t>(legal.size()) || lines.empty()) break;
        std::stable_sort(lines.begin(), lines.end(), [](const RootLine& a, const RootLine& b) { return a.score > b.score; });
        if (lines[0].move == previous) ++stable; else stable = 1;
        previous = lines[0].move;
        const int gap = lines.size() > 1 ? lines[0].score - lines[1].score : INF;
        std::cout << depth << '\t' << uci::moveToUci(lines[0].move) << '\t' << lines[0].score << '\t' << gap << '\t';
        const std::size_t count = std::min<std::size_t>(3, lines.size());
        for (std::size_t j = 0; j < count; ++j) {
            if (j) std::cout << '|';
            std::cout << uci::moveToUci(lines[j].move) << ':' << lines[j].score << ':';
            for (std::size_t i = 0; i < lines[j].pv.size(); ++i) {
                if (i) std::cout << ' ';
                std::cout << uci::moveToUci(lines[j].pv[i]);
            }
        }
        std::cout << '\t' << stable << '\t' << engine.nodes() << '\n' << std::flush;
    }
    return 0;
}
