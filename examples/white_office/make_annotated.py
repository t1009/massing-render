"""checkback の見本: 白模型の事務所の名前つきパースに、手書きふうの指摘を書き込んだ画像を作る。

実際の往復では、名前つきパースを印刷やPDFで渡し、赤ペンで書き込んで返してもらう。ここではそれをまねて、
書き出しフォルダの名前つきパースに、OpenCV で赤い線（少し揺らす）と Pillow で日本語の文字を書き、
白い余白をつけて縮め、JPEG にする（スキャンやメールで返ってきた画像の崩れ方）。

書き込みは3つ:

1. エントランスの庇を丸で囲み「庇をもっと出す」
2. 塔屋へ矢印「塔屋 +1m?」
3. 何もない所（名前のない地面）に書いて矢印「ここに植栽」

checkback は上から番号を振るので、表では [1] 塔屋・[2] 植栽・[3] 庇 になる。
塔屋は目の高さからは見えないので、既定のカメラは鳥瞰（aerial_sw）。

    python examples/white_office/make_annotated.py <書き出しフォルダ> <出す画像.jpg> [--camera aerial_sw]
"""

from __future__ import annotations

import argparse
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from massing_render import fonts
from massing_render.console import safe_output
from massing_render.imaging import read_rgb
from massing_render.render.named import decode_ids
from massing_render.render.outputs import read_manifest

RED = (215, 35, 40)


def _box(idx: np.ndarray, parts: list[str], name: str) -> tuple[int, int, int, int]:
    ys, xs = np.nonzero(idx == parts.index(name) + 1)
    return int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())


def _wobble(pts: np.ndarray, rng: np.random.Generator, amount: float) -> np.ndarray:
    """手書きらしく、点を少し揺らす（ゆっくり変わる揺れ）。"""
    noise = rng.normal(0, amount, (len(pts) // 8 + 2, 2))
    t = np.linspace(0, len(noise) - 1, len(pts))
    smooth = np.stack([np.interp(t, np.arange(len(noise)), noise[:, k]) for k in (0, 1)], axis=1)
    return pts + smooth


def _ellipse(img, center, axes, rng, width):
    a = np.linspace(0.3, 0.3 + 2 * np.pi * 1.06, 160)  # 少し行き過ぎて閉じる
    pts = np.stack([center[0] + axes[0] * np.cos(a), center[1] + axes[1] * np.sin(a)], axis=1)
    pts = _wobble(pts, rng, width * 0.8)
    cv2.polylines(img, [pts.astype(np.int32)], False, RED, width, cv2.LINE_AA)


def _arrow(img, tail, tip, rng, width):
    pts = np.linspace(tail, tip, 40)
    pts = _wobble(pts, rng, width * 0.5)
    pts[-1] = tip
    cv2.polylines(img, [pts.astype(np.int32)], False, RED, width, cv2.LINE_AA)
    d = np.subtract(tip, tail) / np.hypot(*np.subtract(tip, tail))
    head = 6 * width
    for turn in (0.5, -0.5):
        c, s = np.cos(turn), np.sin(turn)
        back = (-(d[0] * c - d[1] * s) * head, -(d[0] * s + d[1] * c) * head)
        cv2.line(
            img,
            tuple(map(int, tip)),
            (int(tip[0] + back[0]), int(tip[1] + back[1])),
            RED,
            width,
            cv2.LINE_AA,
        )


def _text(img: np.ndarray, xy, text: str, size: int) -> np.ndarray:
    pil = Image.fromarray(img)
    ImageDraw.Draw(pil).text(xy, text, fill=RED, font=fonts.font(size))
    return np.asarray(pil).copy()


def annotate(render: Path, camera: str) -> np.ndarray:
    """名前つきパースに指摘を書き込んだ絵。"""
    img = read_rgb(render / f"{camera}_named.png").copy()
    parts = read_manifest(render).parts
    idx = decode_ids(read_rgb(render / f"{camera}_ids.png"))
    h, w = img.shape[:2]
    rng = np.random.default_rng(3)
    width = max(2, w // 400)
    size = max(14, w // 45)

    # 1. 庇を丸で囲む
    x0, y0, x1, y1 = _box(idx, parts, "entrance_canopy")
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    _ellipse(img, (cx, cy), ((x1 - x0) * 0.62, max(14, (y1 - y0) * 1.4)), rng, width)
    img = _text(img, (x1 + w * 0.02, y0 - size * 2.2), "庇をもっと出す", size)

    # 2. 塔屋へ矢印（右上から）
    ys, xs = np.nonzero(idx == parts.index("penthouse") + 1)
    tip = (float(xs.mean()), float(ys.mean()))
    _, py0, px1, _ = _box(idx, parts, "penthouse")
    tail = (px1 + w * 0.05, max(size * 2.5, py0 - h * 0.06))
    _arrow(img, tail, tip, rng, width)
    img = _text(img, (tail[0] + width * 3, tail[1] - size * 1.3), "塔屋 +1m?", size)

    # 3. 何もない所に書いて矢印。名前のない地面のうち、部品からいちばん離れた所（左上）の円の中に、
    #    文字と矢印を収める（部品にかからないので「なし（近いのは〜）」になる）
    free = np.zeros_like(idx, np.uint8)
    m = w // 20
    free[m : h // 2, m : w // 2] = idx[m : h // 2, m : w // 2] == 0
    dist = cv2.distanceTransform(free, cv2.DIST_L2, 5)
    y, x = np.unravel_index(int(np.argmax(dist)), dist.shape)
    r = float(dist[y, x])
    text = "ここに植栽"
    img = _text(img, (x - len(text) * size / 2, y - r * 0.65), text, size)
    _arrow(img, (x + r * 0.05, y - r * 0.65 + size * 1.5), (x - r * 0.3, y + r * 0.5), rng, width)
    return img


def returned(img: np.ndarray) -> np.ndarray:
    """白い余白をつけて縮める（スキャンやメールで返ってきた画像）。"""
    pad = img.shape[1] // 20
    img = cv2.copyMakeBorder(img, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=(255, 255, 255))
    return cv2.resize(img, None, fx=0.8, fy=0.8, interpolation=cv2.INTER_AREA)


def main() -> None:
    safe_output()
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("render", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--camera", default="aerial_sw")
    a = p.parse_args()
    img = returned(annotate(a.render, a.camera))
    ok, buf = cv2.imencode(
        ".jpg", cv2.cvtColor(img, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 75]
    )
    a.out.write_bytes(buf.tobytes())
    print(f"書き込みの見本: {a.out}")


if __name__ == "__main__":
    main()
