"""checkback の書き出し: 切り抜き・番号つきの絵・表（checkback.md）と、作り直しの目印。"""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path

import cv2
import numpy as np

from massing_render.checkback.result import (
    MARKER,
    NUMBERED,
    TABLE,
    CheckbackError,
    CheckbackResult,
    Note,
)
from massing_render.fileio import write_text_atomic
from massing_render.imaging import write_rgb
from massing_render.naming import fold

log = logging.getLogger(__name__)

# --- 書き出し --------------------------------------------------------------------------------


def _crop(img: np.ndarray, box: tuple[int, int, int, int]) -> np.ndarray:
    h, w = img.shape[:2]
    x0, y0, x1, y1 = box
    pad = max(16, (x1 - x0) // 4, (y1 - y0) // 4)
    return img[max(0, y0 - pad) : min(h, y1 + pad + 1), max(0, x0 - pad) : min(w, x1 + pad + 1)]


NUMBER_COLOR = (230, 0, 160)


def _numbered(img: np.ndarray, notes: list[Note]) -> np.ndarray:
    """書き込みごとに枠と番号を書いた全体の絵。"""
    out = np.ascontiguousarray(img.copy())
    h, w = out.shape[:2]
    thick = max(1, w // 640)
    scale = max(0.5, w / 1280)
    for n in notes:
        x0, y0, x1, y1 = n.box
        cv2.rectangle(out, (x0 - 3, y0 - 3), (x1 + 3, y1 + 3), NUMBER_COLOR, thick)
        text = str(n.no)
        (tw, th), base = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, thick + 1)
        tx = min(max(0, x0 - 3), w - tw - 6)
        ty = y0 - 6 if y0 - 6 - th - base >= 0 else min(h - base - 3, y1 + th + 6)
        cv2.rectangle(out, (tx, ty - th - 3), (tx + tw + 6, ty + base), NUMBER_COLOR, -1)
        cv2.putText(
            out,
            text,
            (tx + 3, ty),
            cv2.FONT_HERSHEY_SIMPLEX,
            scale,
            (255, 255, 255),
            thick + 1,
            cv2.LINE_AA,
        )
    return out


def _table(result: CheckbackResult, image: Path) -> str:
    lines = [
        "# 指摘の読み取り（checkback）",
        "",
        f"- 書き込みの画像: {image.name}",
        f"- カメラ: {result.camera}（{result.reference.name} に{result.method}で合わせた。差 {result.score:.1%}）",
        f"- 番号つきの絵: [{NUMBERED}]({NUMBERED})",
    ]
    lines += [f"- 注意: {m}" for m in result.messages]
    lines += [
        "",
        "指摘とどうするは、切り抜き（番号のリンク）を見て書いてください。",
        "",
        "| 番号 | 下の部品 | 位置 | 指摘 | どうする |",
        "| --- | --- | --- | --- | --- |",
    ]
    lines += [
        f"| [{n.no}]({n.crop}) | {n.parts_text()} | {n.position} |  |  |" for n in result.notes
    ]
    return "\n".join(lines) + "\n"


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _read_marker(out: Path) -> dict:
    try:
        data = json.loads((out / MARKER).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_outputs(out: Path, result: CheckbackResult, image: Path, aligned: np.ndarray) -> None:
    """切り抜き・番号つきの絵・表を書き、前に書いて今回書かないものを片付ける。"""
    prev = _read_marker(out)
    table_path = out / TABLE
    if table_path.is_file() and _digest(table_path.read_text(encoding="utf-8")) != prev.get(
        "table"
    ):
        raise CheckbackError(
            f"表（{table_path}）に書き込んだ内容があるので上書きしません。"
            "表を移すか、--out で別の出力先を指定してください"
        )
    out.mkdir(parents=True, exist_ok=True)
    old = [str(n) for n in prev.get("files", [])]
    made: list[str] = []
    table = _table(result, image)
    try:
        for n in result.notes:
            write_rgb(out / n.crop, _crop(aligned, n.box))
            made.append(n.crop)
        write_rgb(out / NUMBERED, _numbered(aligned, result.notes))
        made.append(NUMBERED)
        write_text_atomic(table_path, table)
        made.append(TABLE)
    except BaseException:
        kept = [n for n in old if n not in made and (out / n).is_file()]
        _save_marker(out, made + kept, prev.get("table"))
        raise
    for name in old:
        if fold(name) not in {fold(m) for m in made} and (out / name).is_file():
            (out / name).unlink()
            log.info("前に書いて今回書かない %s を片付けました", name)
    _save_marker(out, made, _digest(table))


def _save_marker(out: Path, files: list[str], table: str | None) -> None:
    write_text_atomic(
        out / MARKER, json.dumps({"files": files, "table": table}, ensure_ascii=False, indent=1)
    )
