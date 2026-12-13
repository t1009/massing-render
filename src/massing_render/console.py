"""画面（標準出力・標準エラー）への出力。"""

from __future__ import annotations

import sys


def safe_output() -> None:
    """書けない文字があっても落ちないようにする。

    Windows でパイプやファイルに出すと、日本語版は cp932、英語版は cp1252 になる。
    cp1252 は日本語を書けないので、書けない文字は \\uXXXX の形で出す（BUG-006）。
    """
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
