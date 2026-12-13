"""compare（並べ図）: 前の版と今の版を、カメラごとに左右に並べる。

- 書き出しフォルダどうし: 両方にあるカメラ（大文字小文字をそろえて比べる）ごとに本番の絵を並べる。
  どちらかに名前つきパースがあれば名前つきどうしも並べ、名前つきがない側は本番の絵にして見出しに「名前なし」
- 画像どうし（竣工写真や外注のパースと、今の絵）も並べる
- 出力先は、書き出しフォルダ自身や元の絵と同じ場所にしない。既定は今の版の書き出しフォルダの中の専用フォルダ
  ``compare/``。画像どうしでは、元の絵のフォルダ（資料フォルダ）の中にも書かない
- 作り直すときは、前に作った並べ図の一覧（印のファイル）を見て、今回作らないものを片付ける。
  途中で失敗しても、作った分と残した分を印に書く。印にないファイルには触らない
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from massing_render import fonts
from massing_render.fileio import write_text_atomic
from massing_render.imaging import read_rgb, write_rgb
from massing_render.naming import fold
from massing_render.render.outputs import MANIFEST, main_images
from massing_render.workdir import documents_folders, is_within, repository_root

log = logging.getLogger(__name__)

COMPARE_DIR = "compare"
MARKER = "compare_manifest.json"
#: 並べた絵の間のすき間と、見出しの帯の高さ（絵の高さに対する割合）
GAP = 16
TITLE_RATIO = 0.06


class CompareError(Exception):
    """並べられない（出力先が使えない・入力が違う）。"""


@dataclass
class CompareResult:
    """作った並べ図。"""

    files: list[Path] = field(default_factory=list)
    #: ファイル名 → (左の見出し, 右の見出し)
    titles: dict[str, tuple[str, str]] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def default_out(after: Path) -> Path:
    """書き出しフォルダどうしの既定の出力先（今の版の書き出しフォルダの中の専用フォルダ）。"""
    return Path(after) / COMPARE_DIR


def _ascii(title: str) -> str:
    return (
        title.replace("前: ", "before: ")
        .replace("今: ", "after: ")
        .replace("（名前なし）", " (no names)")
    )


def side_by_side(left: np.ndarray, right: np.ndarray, titles: tuple[str, str]) -> np.ndarray:
    """2 枚を高さをそろえて左右に並べ、上に見出しを書く。"""
    h = max(left.shape[0], right.shape[0])

    def fit(img: np.ndarray) -> Image.Image:
        pil = Image.fromarray(img)
        w = round(img.shape[1] * h / img.shape[0])
        return pil if pil.height == h else pil.resize((w, h), Image.Resampling.LANCZOS)

    a, b = fit(left), fit(right)
    band = max(18, round(h * TITLE_RATIO))
    canvas = Image.new("RGB", (a.width + GAP + b.width, band + h), (255, 255, 255))
    canvas.paste(a, (0, band))
    canvas.paste(b, (a.width + GAP, band))
    draw = ImageDraw.Draw(canvas)
    f = fonts.font(round(band * 0.6))
    for x, t in ((0, titles[0]), (a.width + GAP, titles[1])):
        draw.text(
            (x + 4, band * 0.15), t if fonts.has_japanese() else _ascii(t), fill=(0, 0, 0), font=f
        )
    return np.asarray(canvas).copy()


# --- 印（前に作った並べ図の一覧） ------------------------------------------------------


def _read_marker(out: Path) -> tuple[list[str], list[str]]:
    """印から (フォルダどうしの並べ図, 画像どうしの並べ図)。

    フォルダどうしは1組のまとまり（made と、途中で失敗したときに残した kept）で、作り直すと入れ替わる。
    画像どうしは1枚ずつ独立なので、作り直しでも片付けない（BUG-011）。
    """
    try:
        data = json.loads((out / MARKER).read_text(encoding="utf-8"))
        folders = [str(n) for n in [*data.get("made", []), *data.get("kept", [])]]
        return folders, [str(n) for n in data.get("images", [])]
    except (OSError, ValueError, AttributeError):
        return [], []


def _write_marker(out: Path, made: list[str], kept: list[str], images: list[str]) -> None:
    write_text_atomic(
        out / MARKER,
        json.dumps({"made": made, "kept": kept, "images": images}, ensure_ascii=False, indent=1),
    )


#: 並べ図の仕事: 書くファイルの名前と、(並べ図, 見出し) を作る関数
Job = tuple[str, Callable[[], tuple[np.ndarray, tuple[str, str]]]]


def _pair(
    before: Path, after: Path, titles: tuple[str, str]
) -> Callable[[], tuple[np.ndarray, tuple[str, str]]]:
    """2枚の絵を読んで左右に並べる関数（ループの中で、そのときの絵を確実につかむ）。"""
    return lambda: (side_by_side(read_rgb(before), read_rgb(after), titles), titles)


def _run(out: Path, jobs: list[Job], *, folders: bool) -> CompareResult:
    """並べ図を作る。途中で失敗したら印を書いて例外を通す。

    フォルダどうし（folders=True）は、前のフォルダどうしの並べ図のうち今回作らないものを片付ける。
    画像どうしは何も片付けず、印の images に足す。
    """
    out.mkdir(parents=True, exist_ok=True)
    prev, images = _read_marker(out)
    result = CompareResult()
    made: list[str] = []
    try:
        for name, job in jobs:
            img, titles = job()
            write_rgb(out / name, img)
            made.append(name)
            result.files.append(out / name)
            result.titles[name] = titles
    except BaseException:
        if folders:
            done = {fold(m) for m in made}
            kept = [n for n in prev if fold(n) not in done and (out / n).is_file()]
            _write_marker(out, made, kept, images)
        else:
            _write_marker(out, prev, [], _add(images, made))
        raise
    if not folders:
        _write_marker(out, prev, [], _add(images, made))
        return result
    now = {fold(m) for m in made}
    for n in prev:
        if fold(n) not in now and (out / n).is_file():
            (out / n).unlink()
            result.notes.append(f"前に作って今回作らない並べ図 {n} を片付けました")
    _write_marker(out, made, [], [n for n in images if fold(n) not in now])
    return result


def _add(names: list[str], more: list[str]) -> list[str]:
    """名前の一覧に足す（大文字小文字をそろえて重ねない）。"""
    seen = {fold(n) for n in names}
    return names + [m for m in more if fold(m) not in seen]


# --- 書き出しフォルダどうし -------------------------------------------------------------


def _check_out(out: Path, forbidden: list[tuple[Path, str]]) -> None:
    repo = repository_root()
    if repo is not None and is_within(out, repo):
        raise CompareError(f"出力先 {out} がリポジトリの中です")
    for folder, why in forbidden:
        if why == "same" and os.path.normcase(os.path.abspath(out)) == os.path.normcase(
            os.path.abspath(folder)
        ):
            raise CompareError(
                f"出力先 {out} が書き出しフォルダ自身か、元の絵と同じ場所です。書き出しフォルダの中に作るときは専用のフォルダ"
                f"（{COMPARE_DIR}/）にします"
            )
        if why == "within" and is_within(out, folder):
            raise CompareError(
                f"出力先 {out} が元の絵と同じ場所（{folder}）です。元の絵のフォルダ（資料フォルダ）には書きません"
            )
        if why == "documents" and is_within(out, folder):
            raise CompareError(
                f"出力先 {out} が、元の絵のある資料フォルダ（{folder}）の中です。資料フォルダには書きません"
            )


def compare_folders(before: Path, after: Path, out: Path) -> CompareResult:
    """書き出しフォルダどうしを、カメラごとに並べる。"""
    before, after, out = Path(before), Path(after), Path(out)
    _check_out(out, [(before, "same"), (after, "same")])
    a, b = main_images(before), main_images(after)
    notes = []
    only_before = sorted(a[k].stem for k in a.keys() - b.keys())
    only_after = sorted(b[k].stem for k in b.keys() - a.keys())
    if only_before:
        notes.append(f"前の版にしかないカメラは並べません: {', '.join(only_before)}")
    if only_after:
        notes.append(f"今の版にしかないカメラは並べません: {', '.join(only_after)}")

    jobs: list[Job] = []
    for key in sorted(a.keys() & b.keys()):
        pa, pb = a[key], b[key]
        cam = pb.stem
        titles = (f"前: {before.name}", f"今: {after.name}")
        jobs.append(
            (
                f"{cam}_compare.png",
                _pair(pa, pb, titles),
            )
        )
        na, nb = pa.with_name(f"{pa.stem}_named.png"), pb.with_name(f"{pb.stem}_named.png")
        if na.is_file() or nb.is_file():
            t = (
                f"前: {before.name}" + ("" if na.is_file() else "（名前なし）"),
                f"今: {after.name}" + ("" if nb.is_file() else "（名前なし）"),
            )
            la, lb = (na if na.is_file() else pa), (nb if nb.is_file() else pb)
            jobs.append(
                (
                    f"{cam}_named_compare.png",
                    _pair(la, lb, t),
                )
            )
    if not jobs:
        raise CompareError(f"{before} と {after} に、両方にあるカメラの絵がありません")
    result = _run(out, jobs, folders=True)
    result.notes[:0] = notes
    return result


def compare_images(before: Path, after: Path, out: Path) -> CompareResult:
    """画像どうし（竣工写真や外注のパースと、今の絵）を並べる。"""
    before, after, out = Path(before), Path(after), Path(out)
    forbidden = []
    for img in (before, after):
        # 元の絵のフォルダには書かない。中のフォルダは、書き出しフォルダ（記録がある）のときだけよい
        forbidden.append((img.parent, "same"))
        if not (img.parent / MANIFEST).is_file():
            forbidden.append((img.parent, "within"))
        # 写真が資料フォルダの下のフォルダにあっても、資料フォルダ全体には書かない
        forbidden += [(f, "documents") for f in documents_folders(img)[1:]]
    _check_out(out, forbidden)
    titles = (f"前: {before.name}", f"今: {after.name}")
    name = f"{after.stem}_vs_{before.stem}.png"
    return _run(out, [(name, _pair(before, after, titles))], folders=False)
