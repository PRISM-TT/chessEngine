# Native chess core

`src/search.cpp` is original alpha-beta search and evaluation code for this
participant. It uses a single-threaded iterative-deepening search, quiescence,
move ordering and a 32 MiB transposition table. The core is built as
`chess-search`; its line protocol is private to the Python harness.

`include/chess.hpp` is the single-header Disservin chess-library rules dependency,
pinned at commit `53e6a841dcda7059a2af363d85f785ef1817304a` and distributed under
the accompanying MIT license. The library supplies board representation, legal
move generation, UCI conversion and rule-state tracking. It does not provide or
contribute search or evaluation code.
