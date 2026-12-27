"""Adapter: expose HeadlessClient as the ``site`` interface used by BotController."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .board import BLACK, WHITE


class HeadlessSite:
    """Duck-typed site adapter for a browser-free gomoku.com client.

    ``client`` is a ``gomoku_bot.headless.HeadlessClient``. The controller only
    needs ``snapshot()`` and ``click_cell(row, col)``.
    """

    def __init__(self, client: Any) -> None:
        self.client = client

    def snapshot(self) -> Dict[str, Any]:
        st = self.client.state()
        moves: List[tuple] = []
        for m in st.get("moves") or []:
            try:
                stone = int(m.get("stone"))
                if stone in (BLACK, WHITE):
                    moves.append((int(m["row"]), int(m["col"]), stone))
            except Exception:
                continue
        status = st.get("status")
        in_game = bool(st.get("gameActive")) and not bool(st.get("ended")) and status == "in_game"
        return {
            "in_game": in_game,
            "my_color": st.get("yourColor") or st.get("playerColor") or st.get("myColor"),
            "my_turn": bool(st.get("yourTurn")),
            "board": st.get("board"),
            "moves": moves,
            "status": status,
            "last_move": st.get("lastMove"),
            "result": st.get("result"),
            "raw": st,
        }

    def click_cell(self, row: int, col: int) -> bool:
        try:
            res = self.client.move(int(row), int(col))
        except Exception:
            return False
        return bool(isinstance(res, dict) and res.get("ok"))
