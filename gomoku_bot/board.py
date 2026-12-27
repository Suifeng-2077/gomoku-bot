"""Shared board constants and tiny helpers.

Coordinates everywhere in this project:
    row 0..14  : top to bottom
    col 0..14  : left to right
    stone      : 0 empty, 1 black, 2 white

Rapfi/Piskvork wire coordinates are (x=col, y=row); conversion lives in engine.py.
"""

from __future__ import annotations

from typing import Iterable, List, Sequence, Tuple

BOARD_SIZE = 15
EMPTY = 0
BLACK = 1
WHITE = 2

Move = Tuple[int, int, int]  # (row, col, stone)
Board = List[List[int]]


def new_board() -> Board:
    return [[EMPTY] * BOARD_SIZE for _ in range(BOARD_SIZE)]


def stone_name(stone: int) -> str:
    return {BLACK: "black", WHITE: "white"}.get(stone, "empty")


def parse_color(name: str) -> int:
    value = (name or "").strip().lower()
    if value in ("black", "b", "1"):
        return BLACK
    if value in ("white", "w", "2"):
        return WHITE
    raise ValueError(f"unknown color: {name!r}")


def other(stone: int) -> int:
    if stone == BLACK:
        return WHITE
    if stone == WHITE:
        return BLACK
    raise ValueError(f"not a stone color: {stone}")


def board_from_moves(moves: Iterable[Move]) -> Board:
    board = new_board()
    for row, col, stone in moves:
        if not (0 <= row < BOARD_SIZE and 0 <= col < BOARD_SIZE):
            raise ValueError(f"move out of board: {(row, col, stone)}")
        if board[row][col] != EMPTY:
            raise ValueError(f"duplicate move at {(row, col)}")
        board[row][col] = stone
    return board


def moves_from_board(board: Sequence[Sequence[int]]) -> List[Move]:
    """Only for display/debug: row-major order is NOT play order."""
    out: List[Move] = []
    for r in range(BOARD_SIZE):
        for c in range(BOARD_SIZE):
            if board[r][c] != EMPTY:
                out.append((r, c, int(board[r][c])))
    return out


def validate_moves(moves: Sequence[Move]) -> None:
    """Basic sanity: alternating colors, Black first, no duplicate cells."""
    seen = set()
    for i, (r, c, s) in enumerate(moves):
        expected = BLACK if i % 2 == 0 else WHITE
        if s != expected:
            raise ValueError(f"move #{i} has stone {s}, expected {expected}")
        if (r, c) in seen:
            raise ValueError(f"duplicate cell {(r, c)}")
        seen.add((r, c))
