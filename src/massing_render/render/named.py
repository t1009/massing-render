"""色分けの絵（``<カメラ>_ids.png``）から、建物の範囲（``_mask``）と名前つきパース（``_named``）を作る。

- 色分けの絵の色を番号に戻す（render/ids.py）。段から離れた色（にじみ）は 255（戻らない）にする
- 戻らない画素が多ければ、色分けの書き出しの設定が欠けている。名前を取り違えるので、名前つきを作らず、
  色分けの絵も残さない（checkback が後で引いて取り違えないように）
- 名前は、部品の内側で縁からいちばん遠い所に書く（細長い部品や穴のある部品でも中に収まる）
- 画素ごとの処理は Pillow の point・ImageChops で行い、Python の繰り返しは縮めた絵の距離の計算だけにする
"""

from __future__ import annotations

import logging
import math
import os
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from massing_render.render.ids import LABELED_CATEGORIES, LEVELS, STEP, TOLERANCE, IdTable

log = logging.getLogger(__name__)

INVALID = 255
#: 戻らない画素がこの割合を超えたら、色分けを使わない
MAX_INVALID = 0.02
#: 建物の範囲に入れる部品の分け
MASK_CATEGORIES = ("building", "facade", "roof", "sign")
#: 縁取りの色（指摘の書き込みに多い赤と紛れない青）
OUTLINE_COLOR = (0, 140, 255)
#: 隙間を埋める幅 = 絵の幅 / これ（640 画素で 5、1920 画素で 15 くらい）
CLOSE_DIVISOR = 128
#: 縁取りの太さ = 絵の幅 / これ（1 なら細い線のまま）
LINE_DIVISOR = 640
#: 名前を書く部品の大きさの下限（絵の画素の数に対する割合）
MIN_LABEL_AREA = 0.001
#: 名前の場所を探すときに縮める先の幅 [画素]
SEARCH_WIDTH = 400


def _channel_lut(scale: int) -> list[int]:
    lut = []
    for c in range(256):
        k = round(c / STEP)
        lut.append(k * scale if abs(c - k * STEP) <= TOLERANCE else 255)
    return lut


_LUTS = [_channel_lut(LEVELS**2), _channel_lut(LEVELS), _channel_lut(1)]


def decode_ids(img: Image.Image) -> Image.Image:
    """色分けの絵 → 番号の絵（L）。戻らない画素は 255。

    色ごとに「段 × 重み」にしてから足す。どれかが段から離れていると 255 になり、足しても 255 で止まる
    （番号の最大は 215 なので 255 と重ならない）。
    """
    r, g, b = (ch.point(lut) for ch, lut in zip(img.convert("RGB").split(), _LUTS, strict=True))
    return ImageChops.add(ImageChops.add(r, g), b)


def invalid_ratio(idx: Image.Image) -> float:
    """戻らなかった画素の割合。"""
    w, h = idx.size
    return idx.histogram()[INVALID] / (w * h)


def _lut(table: IdTable, categories: tuple[str, ...]) -> list[int]:
    lut = [0] * 256
    for i, part in enumerate(table.parts, start=1):
        if table.categories.get(part) in categories:
            lut[i] = 255
    return lut


def mask_image(idx: Image.Image, table: IdTable) -> Image.Image:
    """建物の範囲（建物・外装・屋根・看板を白、ほかを黒）。"""
    return idx.point(_lut(table, MASK_CATEGORIES))


def _odd(n: int) -> int:
    return max(1, n | 1)


def _edges(idx: Image.Image, table: IdTable) -> Image.Image:
    """名前を書く部品ごとの外側の縁。

    部品の範囲を一度ふくらませて縮め（閉じる）、細い隙間を埋めてから縁を取る。ルーバーの羽と隙間のように
    細かく分かれた部品で、羽ごとに縁取りが付いて塗りつぶしたように見えるのを防ぐ。
    """
    w = idx.width
    close = _odd(round(w / CLOSE_DIVISOR))
    hist = idx.histogram()
    out = Image.new("L", idx.size, 0)
    for i, part in enumerate(table.parts, start=1):
        if not hist[i] or table.categories.get(part) not in LABELED_CATEGORIES:
            continue
        lut = [0] * 256
        lut[i] = 255
        m = idx.point(lut)
        if close > 1:
            m = m.filter(ImageFilter.MaxFilter(close)).filter(ImageFilter.MinFilter(close))
        out = ImageChops.lighter(out, ImageChops.subtract(m, m.filter(ImageFilter.MinFilter(3))))
    line = _odd(w // LINE_DIVISOR)
    return out.filter(ImageFilter.MaxFilter(line)) if line > 1 else out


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


def _distance(data: list[int], w: int, h: int) -> list[float]:
    """違う番号の画素（と絵の外）までの距離（3-4 の面取り距離 / 3）。"""
    inf = float(w + h) * 3
    d = [inf] * (w * h)
    for y in range(h):
        for x in range(w):
            i = y * w + x
            v = data[i]
            if x == 0 or y == 0 or x == w - 1 or y == h - 1:
                d[i] = 3
                continue
            best = d[i]
            for j, c in ((i - 1, 3), (i - w, 3), (i - w - 1, 4), (i - w + 1, 4)):
                best = min(best, d[j] + c if data[j] == v else c)
            d[i] = best
    for y in range(h - 1, -1, -1):
        for x in range(w - 1, -1, -1):
            i = y * w + x
            if x == 0 or y == 0 or x == w - 1 or y == h - 1:
                continue
            v = data[i]
            best = d[i]
            for j, c in ((i + 1, 3), (i + w, 3), (i + w + 1, 4), (i + w - 1, 4)):
                best = min(best, d[j] + c if data[j] == v else c)
            d[i] = best
    return [v / 3 for v in d]


def label_points(idx: Image.Image, table: IdTable) -> list[Label]:
    """名前を書く部品ごとに、内側で縁からいちばん遠い所。大きい部品から並べる。"""
    w, h = idx.size
    hist = idx.histogram()
    wanted = {
        i
        for i, part in enumerate(table.parts, start=1)
        if table.categories.get(part) in LABELED_CATEGORIES and hist[i] >= MIN_LABEL_AREA * w * h
    }
    if not wanted:
        return []
    f = max(1, math.ceil(w / SEARCH_WIDTH))
    small = idx.resize((max(1, w // f), max(1, h // f)), Image.Resampling.NEAREST)
    sw, sh = small.size
    data = list(small.tobytes())  # L の絵は1画素1バイト
    dist = _distance(data, sw, sh)
    best: dict[int, tuple[float, int]] = {}
    for k, v in enumerate(data):
        if v in wanted and dist[k] > best.get(v, (-1.0, 0))[0]:
            best[v] = (dist[k], k)
    labels = [
        Label(
            table.parts[i - 1],
            (k % sw + 0.5) * w / sw,
            (k // sw + 0.5) * h / sh,
            hist[i],
            d * f,
        )
        for i, (d, k) in best.items()
    ]
    return sorted(labels, key=lambda lb: -lb.area)


def _font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    try:
        return ImageFont.load_default(size=size)
    except (TypeError, OSError):  # FreeType のない Pillow
        return ImageFont.load_default()


def named_image(main: Image.Image, idx: Image.Image, table: IdTable) -> Image.Image:
    """名前つきパース: 名前を書く部品の縁取りと、名前の札を書いた絵（元の絵は書き換えない）。"""
    out = main.convert("RGB").copy()
    edges = _edges(idx, table)
    out.paste(OUTLINE_COLOR, mask=edges)
    draw = ImageDraw.Draw(out)
    size = max(11, round(out.width / 90))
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
    return out


def _save(img: Image.Image, path: Path) -> None:
    tmp = path.with_name(path.name + ".tmp.png")
    img.save(tmp)
    os.replace(tmp, path)


def make_work_images(out: Path, camera: str, table: IdTable) -> tuple[list[Path], list[str]]:
    """カメラ1つの色分けの絵から、建物の範囲と名前つきパースを書く。(書いたファイル, 注意) を返す。"""
    ids_path = out / f"{camera}_ids.png"
    main_path = out / f"{camera}.png"
    if not ids_path.is_file():
        return [], [f"{ids_path.name} がないので、{camera} の名前つきパースを作れません"]
    with Image.open(ids_path) as img:
        idx = decode_ids(img)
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
    _save(mask_image(idx, table), mask_path)
    with Image.open(main_path) as main:
        _save(named_image(main, idx, table), named_path)
    return [ids_path, mask_path, named_path], []
