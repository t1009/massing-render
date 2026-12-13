"""checkback（指摘の読み取り）: 名前つきパースに手書きで書き込んで返された画像から、書き込みを1つずつ取り出し、
下の部品を表にする。

流れ:

1. どのカメラの絵かを決める。カメラごとに、元の絵（名前つきパース、なければ本番の絵）へ書き込みの画像を合わせ、
   差の少ないカメラを採る。合わせ方は、縦横比が同じなら伸ばし（白い余白は切り落とす）。伸ばして差が多いときだけ
   特徴点（SIFT と、回転・等倍の拡大縮小・平行移動だけの cv2.estimateAffinePartial2D）でも合わせ、
   差がはっきり少ないほうを採る。比べるのは、どちらも元の絵が写っている所だけ（縁を決め打ちで消さない）
2. 書き込みを色の差で取る。Lab で明るさの重みを下げ、元の絵の近くの色の幅（最小・最大の箱）から外れた分を差にする。
   縮めて戻したぼやけや JPEG のにじみは近くの色を混ぜた色なので箱に入り、色のついたペンの線は箱から外れる
3. 近い線を1つの書き込みにまとめ（線を太らせて連結成分を取る。形を削る処理は細い文字の線を途切れさせるので使わない）、
   ごみは画素の数で消す
4. 下の部品を、書き出しのときの色分けの絵から引く。囲んだ書き込みは囲んだ中の部品、中に部品がなければ線の下の部品、
   線の下にもなければ「なし（近いのは〜）」
5. 切り抜き、番号を振った全体の絵、表（番号・下の部品・位置・指摘・どうする）を書く。指摘とどうするは空けておく
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from massing_render.checkback.align import (
    CLEARLY,
    CLOSE,
    MATCH_MAX,
    STRETCH_GOOD,
    ColorBox,
    Fit,
    fit_image,
    lab,
)
from massing_render.checkback.notes import BOX_RADIUS, check_fit, find_notes, note_mask, part_ids
from massing_render.checkback.output import write_outputs
from massing_render.checkback.result import (
    CAUSES,
    MARKER,
    NUMBERED,
    OUT_PREFIX,
    TABLE,
    CheckbackError,
    CheckbackResult,
    Note,
    default_out,
)
from massing_render.imaging import read_rgb
from massing_render.naming import fold
from massing_render.render.outputs import MANIFEST, main_images, read_manifest
from massing_render.workdir import is_within, repository_root

__all__ = [
    "MARKER",
    "NUMBERED",
    "OUT_PREFIX",
    "TABLE",
    "CheckbackError",
    "CheckbackResult",
    "Note",
    "checkback",
    "default_out",
]

log = logging.getLogger(__name__)

# --- カメラ ------------------------------------------------------------------------------


@dataclass
class _Camera:
    name: str
    main: Path
    named: Path | None

    def references(self) -> list[Path]:
        """書き込みの元になったかもしれない絵（名前つきパースを先に）。"""
        return [p for p in (self.named, self.main) if p is not None]


def _cameras(render: Path) -> list[_Camera]:
    images = main_images(render)
    manifest = read_manifest(render)
    names = manifest.cameras if manifest else [p.stem for p in images.values()]
    cams = []
    for name in names:
        main = images.get(fold(name))
        if main is None:
            continue
        named = main.with_name(f"{main.stem}_named.png")
        cams.append(_Camera(main.stem, main, named if named.is_file() else None))
    return cams


def _scores(fits: dict[str, tuple[Path, Fit | None]]) -> str:
    return "、".join(
        f"{c} 差 {f.rank:.0%}" if f else f"{c} 合わせられない" for c, (_, f) in fits.items()
    )


def _choose(
    fits: dict[str, tuple[Path, Fit | None]], camera: str | None, image: Path
) -> tuple[str, Path, Fit, list[str]]:
    """どのカメラの絵かを決める。決められなければ CheckbackError。"""
    ranked = sorted(
        ((c, ref, f) for c, (ref, f) in fits.items() if f is not None), key=lambda t: t[2].rank
    )
    names = ", ".join(fits)
    if camera is not None:
        key = fold(camera)
        chosen = next((t for t in ranked if fold(t[0]) == key), None)
        if not any(fold(c) == key for c in fits):
            raise CheckbackError(f"カメラ {camera} がありません（カメラ: {names}）")
        others = [t for t in ranked if fold(t[0]) != key]
        best_other = others[0] if others else None
        mine = chosen[2].rank if chosen else 1.0
        if best_other and best_other[2].rank <= MATCH_MAX and best_other[2].rank < CLEARLY * mine:
            raise CheckbackError(
                f"指定のカメラ {camera} より、{best_other[0]} のほうがはっきり合います（{_scores(fits)}）。"
                "カメラの指定を確かめてください"
            )
        if chosen is None or mine > MATCH_MAX:
            raise CheckbackError(
                f"{image.name} が、指定のカメラ {camera} の絵と合いません（{_scores(fits)}）。{CAUSES}"
            )
        msgs = []
        if best_other and best_other[2].rank < mine / CLOSE:
            msgs.append(
                f"指定のカメラ {chosen[0]} とほかのカメラ {best_other[0]} の合い方が近いです"
                f"（{_scores(fits)}）。取り違えていないか、番号つきの絵で確かめてください"
            )
        return chosen[0], chosen[1], chosen[2], msgs
    if not ranked or ranked[0][2].rank > MATCH_MAX:
        raise CheckbackError(
            f"{image.name} が、どのカメラの絵とも合いません（カメラ: {names}。{_scores(fits)}）。{CAUSES}"
        )
    if len(ranked) > 1 and ranked[0][2].rank >= CLEARLY * ranked[1][2].rank:
        raise CheckbackError(
            f"どのカメラの絵か決められません（{_scores(fits)}）。--camera でカメラを指定してください。"
            f"{CAUSES}"
        )
    return ranked[0][0], ranked[0][1], ranked[0][2], []


# --- 入口 --------------------------------------------------------------------------------------


def _same(a: Path, b: Path) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _check_out(out: Path, render: Path, image: Path) -> None:
    repo = repository_root()
    if repo is not None and is_within(out, repo):
        raise CheckbackError(f"出力先 {out} がリポジトリの中です")
    if _same(out, render):
        raise CheckbackError(
            f"出力先 {out} が書き出しフォルダ自身です。既定の {OUT_PREFIX}<画像の名前>/ のような"
            "専用のフォルダにしてください"
        )
    # 元の絵のフォルダ（資料フォルダ）には書かない。書き出しフォルダの中に置かれた画像なら、その中の専用フォルダはよい
    folder = image.parent
    if _same(out, folder) or (not (folder / MANIFEST).is_file() and is_within(out, folder)):
        raise CheckbackError(
            f"出力先 {out} が元の絵（{image.name}）と同じ場所です。資料フォルダには書きません"
        )


def checkback(
    render: Path, image: Path, *, camera: str | None = None, out: Path | None = None
) -> CheckbackResult:
    """書き込みの画像を読み、書き込みと下の部品を表にする。"""
    render, image = Path(render), Path(image)
    if image.suffix.lower() == ".pdf":
        raise CheckbackError(
            "PDF のページはまだ読めません（図面の PDF を読む段階4で、PDF の読み方と一緒に作ります）。"
            "ページを PNG か JPEG に書き出して渡してください"
        )
    out = Path(out) if out is not None else default_out(render, image)
    _check_out(out, render, image)
    if not render.is_dir():
        raise CheckbackError(f"書き出しフォルダ {render} がありません")
    cams = _cameras(render)
    if not cams:
        raise CheckbackError(f"書き出しフォルダ {render} にカメラの絵がありません")
    try:
        img = read_rgb(image)
    except (OSError, ValueError) as e:
        raise CheckbackError(f"書き込みの画像を読めません: {image}（{e}）") from e

    fits: dict[str, tuple[Path, Fit | None]] = {}
    labs: dict[Path, np.ndarray] = {}
    for cam in cams:
        best: tuple[Path, Fit | None] = (cam.references()[0], None)
        for ref_path in cam.references():
            ref = read_rgb(ref_path)
            labs[ref_path] = lab(ref)
            fit = fit_image(img, ref, ColorBox.of(labs[ref_path], BOX_RADIUS))
            log.info(
                "%s: %s",
                ref_path.name,
                fit and f"{fit.method} 差 {fit.score:.1%} 写り {fit.cover:.0%}",
            )
            if fit is not None and (best[1] is None or fit.rank < best[1].rank):
                best = (ref_path, fit)
            if fit is not None and fit.rank <= STRETCH_GOOD:
                break
        fits[cam.name] = best
    name, ref_path, fit, messages = _choose(fits, camera, image)
    log.info("カメラ %s（%s、%s で合わせた）", name, ref_path.name, fit.method)

    mask, strong = note_mask(fit, labs[ref_path])
    check_fit(fit, mask, ColorBox.of(labs[ref_path], BOX_RADIUS), ref_path)
    idx, parts, why = part_ids(render, name, mask.shape)
    if why:
        messages.append(why)
    notes = find_notes(mask, strong, idx, parts)
    for n in notes:
        n.crop = f"note_{n.no:02d}.png"
    if not notes:
        messages.append(
            "書き込みを1か所も取れませんでした。暗い面に黒、明るい面に白のペンは、色の差がないので取れません。"
            "色のついたペン（赤など）で書いてもらってください"
        )
    result = CheckbackResult(
        out, name, ref_path, fit.method, fit.matrix, fit.score, notes, messages
    )
    write_outputs(out, result, image, fit.warped)
    return result
