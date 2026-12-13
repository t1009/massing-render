"""空の画像（Radiance .hdr、正距円筒）を読み、太陽の位置を探す。部品を足さず、標準ライブラリだけで読む。

空の画像の太陽を、資料の日時から計算した太陽の方位に回してそろえるために使う（光は太陽のライトで当て、
空の画像は写る空と映り込みだけ。ずれると、影と空の明るい側が食い違う）。

向きの決まり（Blender の正距円筒）: 横位置 u の真ん中（0.5）が +X、u が増えると時計回り（上から見て）。
つまり +X から反時計回りの角度は φ(u) = −(u − 0.5)·2π。思い込みで逆に回しやすいので、
Blender のテストで方位を変えて撮って確かめる（tests/test_blender.py）。
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

Pixel = tuple[float, float, float]

_SIZE = re.compile(rb"-Y (\d+) \+X (\d+)")


@dataclass(frozen=True)
class SunSpot:
    """空の画像の中の太陽。"""

    #: 横位置（0〜1、左端が 0）
    u: float
    #: 高さ [度]（画像の上端が 90）
    elevation_deg: float
    #: いちばん明るい画素の明るさ（RGB の最大）
    peak: float
    #: 上半分（空）の明るさの中央値（RGB の最大）。写る空の明るさをそろえ、太陽の円盤を消す目安
    sky_median: float = 0.0


def u_to_angle(u: float) -> float:
    """横位置 u を、+X から反時計回りの角度 [ラジアン] にする（Blender の正距円筒の決まり）。"""
    return -(u - 0.5) * 2 * math.pi


def angle_to_u(phi: float) -> float:
    """+X から反時計回りの角度を、横位置 u（0〜1）にする。"""
    return (0.5 - phi / (2 * math.pi)) % 1.0


# --- 書く（テストの空の画像を作る） ----------------------------------------------------


def _rgbe(p: Pixel) -> bytes:
    v = max(p)
    if v < 1e-32:
        return b"\0\0\0\0"
    m, e = math.frexp(v)
    scale = m * 256.0 / v
    return bytes([min(255, int(c * scale)) for c in p] + [e + 128])


def _rle_channel(data: bytes) -> bytes:
    """1色分の行を、新しい形式の連の符号にする（ここでは連にせず、128 個ずつそのまま並べる）。"""
    out = bytearray()
    for i in range(0, len(data), 128):
        chunk = data[i : i + 128]
        out.append(len(chunk))
        out += chunk
    return bytes(out)


def write_hdr(
    path: Path, width: int, height: int, pixel: Callable[[int, int], Pixel], *, rle: bool = True
) -> None:
    """.hdr を書く。pixel(x, y) が線形の RGB を返す。y=0 が上の行。rle=False なら圧縮しない。"""
    if rle and not 8 <= width < 32768:
        raise ValueError("連の符号にできる幅は 8〜32767 です")
    out = bytearray(b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n")
    out += f"-Y {height} +X {width}\n".encode()
    for y in range(height):
        row = [_rgbe(pixel(x, y)) for x in range(width)]
        if not rle:
            out += b"".join(row)
            continue
        out += bytes([2, 2, width >> 8, width & 0xFF])
        for c in range(4):
            out += _rle_channel(bytes(px[c] for px in row))
    Path(path).write_bytes(bytes(out))


# --- 読む --------------------------------------------------------------------------


def _header(data: bytes) -> tuple[int, int, int]:
    """(幅, 高さ, 画素の始まり) を返す。"""
    if not (data.startswith(b"#?RADIANCE") or data.startswith(b"#?RGBE")):
        raise ValueError("Radiance の .hdr ではありません（先頭が #?RADIANCE でない）")
    end = data.find(b"\n\n")
    if end < 0:
        raise ValueError(".hdr の見出しが終わっていません")
    header = data[:end]
    if b"FORMAT=" in header and b"32-bit_rle_rgbe" not in header:
        raise ValueError(".hdr の形式が 32-bit_rle_rgbe ではありません")
    line_end = data.find(b"\n", end + 2)
    m = _SIZE.fullmatch(data[end + 2 : line_end].strip())
    if m is None:
        raise ValueError(
            ".hdr の大きさの行が '-Y 高さ +X 幅' ではありません（向きの違う画像は読みません）"
        )
    return int(m.group(2)), int(m.group(1)), line_end + 1


def _read_rows(data: bytes, width: int, height: int, pos: int):
    """1行ずつ、(r, g, b, e) の4つの bytes を返す。"""
    for _ in range(height):
        if (
            8 <= width < 32768
            and data[pos] == 2
            and data[pos + 1] == 2
            and (data[pos + 2] << 8 | data[pos + 3]) == width
        ):
            pos += 4
            chans = []
            for _c in range(4):
                buf = bytearray()
                while len(buf) < width:
                    n = data[pos]
                    pos += 1
                    if n > 128:
                        buf += bytes([data[pos]]) * (n - 128)
                        pos += 1
                    else:
                        buf += data[pos : pos + n]
                        pos += n
                if len(buf) != width:
                    raise ValueError(".hdr の行の長さが合いません")
                chans.append(bytes(buf))
            yield chans
        else:
            raw = data[pos : pos + 4 * width]
            if len(raw) != 4 * width:
                raise ValueError(".hdr の画素が足りません")
            pos += 4 * width
            yield [raw[0::4], raw[1::4], raw[2::4], raw[3::4]]


def read_hdr(path: Path) -> tuple[int, int, list[list[Pixel]]]:
    """.hdr を読み、(幅, 高さ, 行の並び) を返す。小さい画像（テスト）向け。"""
    data = Path(path).read_bytes()
    w, h, pos = _header(data)
    rows = []
    for r, g, b, e in _read_rows(data, w, h, pos):
        rows.append(
            [
                tuple(c * math.ldexp(1.0, e[x] - 136) if e[x] else 0.0 for c in (r[x], g[x], b[x]))
                for x in range(w)
            ]
        )
    return w, h, rows


#: 空の明るさの中央値を取るときの間引き（縦横とも）
_SAMPLE_STEP = 4


def find_sun(path: Path) -> SunSpot:
    """いちばん明るい画素を太陽とみなす。あわせて、空の明るさの中央値を測る。

    指数（e）と RGB の最大で比べるので、全部の画素を小数に直さずに済む（2k の空で数秒）。
    """
    data = Path(path).read_bytes()
    w, h, pos = _header(data)
    best = (-1, -1)
    at = (0, 0)
    samples: list[float] = []
    for y, (r, g, b, e) in enumerate(_read_rows(data, w, h, pos)):
        if y < h // 2 and y % _SAMPLE_STEP == 0:
            samples += [
                max(r[x], g[x], b[x]) * math.ldexp(1.0, e[x] - 136) if e[x] else 0.0
                for x in range(0, w, _SAMPLE_STEP)
            ]
        top = max(e)
        if top < best[0]:
            continue
        for x in range(w):
            if e[x] == top:
                key = (top, max(r[x], g[x], b[x]))
                if key > best:
                    best, at = key, (x, y)
    x, y = at
    samples.sort()
    return SunSpot(
        u=(x + 0.5) / w,
        elevation_deg=(0.5 - (y + 0.5) / h) * 180.0,
        peak=best[1] * math.ldexp(1.0, best[0] - 136) if best[0] > 0 else 0.0,
        sky_median=samples[len(samples) // 2] if samples else 0.0,
    )
