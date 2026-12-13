"""ファイルの書き方。"""

from __future__ import annotations

import os
from pathlib import Path


def write_text_atomic(path: Path, text: str) -> None:
    """一時ファイルに書いてから置き換える。途中で落ちても、前の中身か新しい中身のどちらかが残る。

    改行は LF、文字コードは UTF-8 にそろえる（Windows の既定に頼らない）。
    """
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)
