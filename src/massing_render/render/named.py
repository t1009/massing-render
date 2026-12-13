"""色分けの絵（``<カメラ>_ids.png``）から、建物の範囲（``_mask``）と名前つきパース（``_named``）を作る。

- 色分けの絵の色を番号に戻す（render/ids.py）。段から離れた色（にじみ）は 255（戻らない）にする
- 戻らない画素が多ければ、色分けの書き出しの設定が欠けている。名前を取り違えるので、名前つきを作らず、
  色分けの絵も残さない（checkback が後で引いて取り違えないように）
- 縁取りは、部品ごとに範囲を閉じて（OpenCV の morphologyEx）から外側の縁を取る
- 名前は、部品の内側で縁からいちばん遠い所に書く（OpenCV の distanceTransform）。名前の札は Pillow で描く
- 絵は RGB の uint8 の NumPy 配列で扱う（massing_render.imaging）
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from massing_render.imaging import read_rgb, write_gray, write_rgb
from massing_render.render.ids import LABELED_CATEGORIES, LEVELS, STEP, TOLERANCE, IdTable

log = logging.getLogger(__name__)

INVALID = 255
#: 戻らない画素がこの割合を超えたら、色分けを使わない
MAX_INVALID = 0.02
#: 建物の範囲に入れる部品の分け
MASK_CATEGORIES = ("building", "facade", "roof", "sign")
#: 縁取りの色（指摘の書き込みに多い赤と紛れない青）
OUTLINE_COLOR = (0, 140, 255)
#: 名前を書く部品の大きさの下限（絵の画素の数に対する割合）
MIN_LABEL_AREA = 0.001
#: 隙間を埋める幅 = 絵の幅 / これ（640 画素で 5、1920 画素で 15 くらい）
CLOSE_DIVISOR = 128
#: 縁取りの太さ = 絵の幅 / これ（1 なら細い線のまま）
LINE_DIVISOR = 640


def _level_lut() -> np.ndarray:
    c = np.arange(256)
    k = np.rint(c / STEP).astype(int)
    return np.where(np.abs(c - k * STEP) <= TOLERANCE, k, INVALID).astype(np.uint8)


_LEVEL = _level_lut()


def decode_ids(rgb: np.ndarray) -> np.ndarray:
    """色分けの絵（RGB）→ 番号の絵（uint8）。戻らない画素は 255（番号の最大は 215 なので重ならない）。"""
    lv = _LEVEL[np.asarray(rgb)[..., :3]]
    idx = lv[..., 0].astype(np.int32) * LEVELS**2 + lv[..., 1] * LEVELS + lv[..., 2]
    idx[(lv == INVALID).any(axis=2)] = INVALID
    return idx.astype(np.uint8)


def invalid_ratio(idx: np.ndarray) -> float:
    """戻らなかった画素の割合。"""
    return float(np.count_nonzero(idx == INVALID)) / idx.size


def _lut(table: IdTable, categories: tuple[str, ...]) -> np.ndarray:
    lut = np.zeros(256, np.uint8)
    for i, part in enumerate(table.parts, start=1):
        if table.categories.get(part) in categories:
            lut[i] = 255
    return lut


def mask_image(idx: np.ndarray, table: IdTable) -> np.ndarray:
    """建物の範囲（建物・外装・屋根・看板を 255、ほかを 0）。"""
    return _lut(table, MASK_CATEGORIES)[idx]


def _labeled_present(idx: np.ndarray, table: IdTable) -> list[int]:
    counts = np.bincount(idx.ravel(), minlength=256)
    return [
        i
        for i, part in enumerate(table.parts, start=1)
        if counts[i] and table.categories.get(part) in LABELED_CATEGORIES
    ]


def _odd(n: int) -> int:
    return max(1, n | 1)


def _edges(idx: np.ndarray, table: IdTable) -> np.ndarray:
    """名前を書く部品ごとの外側の縁（255）。

    部品の範囲を閉じて（ふくらませて縮める）細い隙間を埋めてから縁を取る。ルーバーの羽と隙間のように
    細かく分かれた部品で、羽ごとに縁取りが付いて塗りつぶしたように見えるのを防ぐ。
    """
    w = idx.shape[1]
    close = _odd(round(w / CLOSE_DIVISOR))
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (close, close))
    small = np.ones((3, 3), np.uint8)
    out = np.zeros(idx.shape, np.uint8)
    for i in _labeled_present(idx, table):
        m = (idx == i).astype(np.uint8) * 255
        if close > 1:
            m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, kernel)
        out |= m - cv2.erode(m, small)
    line = _odd(w // LINE_DIVISOR)
    return cv2.dilate(out, np.ones((line, line), np.uint8)) if line > 1 else out


@dataclass(frozen=True)
class Label:
    """名前を書く場所。"""

    part: str
    x: float
    y: float
    #: 部品の見えている画素の数
    area: int
    #: 縁からの距離 [画素]
    clearance: float


def _clearance(idx: np.ndarray) -> np.ndarray:
    """各画素から、違う番号の画素（と絵の外）までの距離。"""
    inner = np.ones(idx.shape, np.uint8)
    inner[:, :-1][idx[:, :-1] != idx[:, 1:]] = 0
    inner[:, 1:][idx[:, 1:] != idx[:, :-1]] = 0
    inner[:-1, :][idx[:-1, :] != idx[1:, :]] = 0
    inner[1:, :][idx[1:, :] != idx[:-1, :]] = 0
    inner[[0, -1], :] = 0
    inner[:, [0, -1]] = 0
    return cv2.distanceTransform(inner, cv2.DIST_L2, 3)


def label_points(idx: np.ndarray, table: IdTable) -> list[Label]:
    """名前を書く部品ごとに、内側で縁からいちばん遠い所。大きい部品から並べる。"""
    counts = np.bincount(idx.ravel(), minlength=256)
    wanted = [i for i in _labeled_present(idx, table) if counts[i] >= MIN_LABEL_AREA * idx.size]
    if not wanted:
        return []
    dist = _clearance(idx)
    labels = []
    for i in wanted:
        d = np.where(idx == i, dist, -1.0)
        y, x = np.unravel_index(int(np.argmax(d)), d.shape)
        labels.append(Label(table.parts[i - 1], x + 0.5, y + 0.5, int(counts[i]), float(d[y, x])))
    return sorted(labels, key=lambda lb: -lb.area)


def _font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    try:
        return ImageFont.load_default(size=size)
    except (TypeError, OSError):  # FreeType のない Pillow
        return ImageFont.load_default()


def named_image(main: np.ndarray, idx: np.ndarray, table: IdTable) -> np.ndarray:
    """名前つきパース: 名前を書く部品の縁取りと、名前の札を書いた絵（元の絵は書き換えない）。"""
    out = np.asarray(main)[..., :3].copy()
    out[_edges(idx, table) > 0] = OUTLINE_COLOR
    img = Image.fromarray(out)
    draw = ImageDraw.Draw(img)
    size = max(11, round(img.width / 90))
    font = _font(size)
    pad = max(2, size // 4)
    placed: list[tuple[float, float, float, float]] = []
    for lb in label_points(idx, table):
        left, top, right, bottom = draw.textbbox((0, 0), lb.part, font=font)
        tw, th = right - left + 2 * pad, bottom - top + 2 * pad
        for dy in (0.0, th * 1.2, -th * 1.2, th * 2.4, -th * 2.4):
            box = (lb.x - tw / 2, lb.y - th / 2 + dy, lb.x + tw / 2, lb.y + th / 2 + dy)
            if not any(
                box[0] < b[2] and b[0] < box[2] and box[1] < b[3] and b[1] < box[3] for b in placed
            ):
                break
        else:
            log.info("名前の札が重なるので書きません: %s", lb.part)
            continue
        placed.append(box)
        draw.rectangle(box, fill=(255, 255, 255), outline=OUTLINE_COLOR, width=max(1, size // 8))
        draw.text((box[0] + pad - left, box[1] + pad - top), lb.part, fill=(0, 0, 0), font=font)
    return np.asarray(img).copy()


def make_work_images(out: Path, camera: str, table: IdTable) -> tuple[list[Path], list[str]]:
    """カメラ1つの色分けの絵から、建物の範囲と名前つきパースを書く。(書いたファイル, 注意) を返す。"""
    ids_path = out / f"{camera}_ids.png"
    main_path = out / f"{camera}.png"
    if not ids_path.is_file():
        return [], [f"{ids_path.name} がないので、{camera} の名前つきパースを作れません"]
    idx = decode_ids(read_rgb(ids_path))
    bad = invalid_ratio(idx)
    if bad > MAX_INVALID:
        ids_path.unlink()
        return [], [
            f"{camera} の色分けの色が戻りません（戻らない画素 {bad:.1%}）。名前を取り違えるので、"
            "名前つきパースを作らず、色分けの絵も残しません。書き出しの設定（表示変換なし・"
            "縁のにじみなし・ディザなし）を確かめてください"
        ]
    mask_path = out / f"{camera}_mask.png"
    named_path = out / f"{camera}_named.png"
    write_gray(mask_path, mask_image(idx, table))
    write_rgb(named_path, named_image(read_rgb(main_path), idx, table))
    return [ids_path, mask_path, named_path], []
