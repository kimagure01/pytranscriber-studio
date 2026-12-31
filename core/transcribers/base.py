"""轉錄引擎基底定義。"""
from __future__ import annotations

from typing import Callable, Optional

ProgressCallback = Callable[[float, str], None]
CancelCheck = Callable[[], bool]


def check_cancelled(cancel_check: Optional[CancelCheck]) -> None:
    if cancel_check and cancel_check():
        raise RuntimeError("使用者已取消轉錄工作。")
