"""見出しなどに日本語を書くための字体を探す（Pillow の ImageFont で読む）。

字体の画像はリポジトリに入れず、その PC に入っている字体を使う。見つからなければ英語の見出しに切り替える
（呼ぶ側が has_japanese を見る）。
"""

from __future__ import annotations

import os
import shutil
import subprocess
from functools import cache
from pathlib import Path

from PIL import ImageFont

_CANDIDATES = [
    # Windows
    "NotoSansJP-VF.ttf",
    "YuGothM.ttc",
    "meiryo.ttc",
    "msgothic.ttc",
    # macOS
    "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    # Linux
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/fonts-japanese-gothic.ttf",
]


@cache
def japanese_font_path() -> Path | None:
    """日本語の書ける字体のファイル。なければ None。"""
    windows = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    for c in _CANDIDATES:
        p = Path(c) if os.path.isabs(c) else windows / c
        if p.is_file():
            return p
    if shutil.which("fc-match"):
        try:
            out = subprocess.run(
                ["fc-match", "-f", "%{file}", ":lang=ja"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            out = ""
        if out and Path(out).is_file():
            return Path(out)
    return None


def has_japanese() -> bool:
    """日本語の字体があるか。"""
    return japanese_font_path() is not None


def font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    """日本語の字体（なければ Pillow の既定の字体）。"""
    path = japanese_font_path()
    if path is not None:
        try:
            return ImageFont.truetype(str(path), size)
        except OSError:
            pass
    try:
        return ImageFont.load_default(size=size)
    except (TypeError, OSError):
        return ImageFont.load_default()
