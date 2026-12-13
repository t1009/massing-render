"""Poly Haven（CC0）の素材を初回に取ってきて、取り置く。

- 取り置きの場所は環境変数 ``MASSING_RENDER_ASSETS``。書かなければ作業フォルダの根の ``.assets``
  （物件の名前は英数字と ``_`` ``-`` だけなので、``.`` で始まるフォルダは物件と重ならない）
- 素材ごとに ``<取り置き>/<id>/`` に画像と ``info.json``（作者・ファイル・空の太陽の位置）を置く。
  ``info.json`` は最後に書くので、途中で止まった取り置きは使わない
- 取ってきたファイルは md5 を確かめてから置く。合わなければ置かない
- 通信しない指定（offline）か、通信できないときは、その素材を使わず色だけにして注意を出す
- 送るのは決まった URL への GET だけで、利用者の情報は送らない（User-Agent も道具の名前だけ）
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from massing_render import __version__
from massing_render.assets.catalog import (
    API,
    HDRI_RESOLUTION,
    LICENSE,
    PAGE,
    SKY,
    TEXTURE_RESOLUTION,
    TEXTURES,
    AssetSpec,
)
from massing_render.assets.hdr import SunSpot, find_sun
from massing_render.fileio import write_text_atomic
from massing_render.workdir import workdir_root

log = logging.getLogger(__name__)

ENV_ASSETS = "MASSING_RENDER_ASSETS"
USER_AGENT = f"massing-render/{__version__}"
TIMEOUT = 60
INFO = "info.json"

#: 質感で使う地図（Poly Haven の files の鍵 → 道具の中の名前）。法線の地図は使わない（UV を持たないため）
_TEXTURE_MAPS = {"Diffuse": "color", "Displacement": "height"}
_SAFE_NAME = re.compile(r"[A-Za-z0-9_.-]+")

Fetch = Callable[[str], bytes]


def assets_dir() -> Path:
    """素材の取り置きの場所。"""
    env = os.environ.get(ENV_ASSETS)
    return Path(env) if env else workdir_root() / ".assets"


def fetch_url(url: str) -> bytes:
    """URL を GET で取る。"""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as res:  # 決まった https の URL だけ
        return res.read()


@dataclass(frozen=True)
class TextureFiles:
    """質感1つの画像。"""

    color: Path
    #: 高さの地図。凹凸はこれから作る
    height: Path | None
    #: 1枚が表す実物の大きさ [m]
    size_m: float


@dataclass(frozen=True)
class SkyFile:
    """空の画像。"""

    path: Path
    sun: SunSpot


@dataclass(frozen=True)
class Credit:
    """使った素材と作者（レポートと README に出す）。"""

    asset_id: str
    name: str
    authors: tuple[str, ...]
    license: str
    url: str


@dataclass
class Assets:
    """取り置いた素材のうち、今回使えるもの。"""

    textures: dict[str, TextureFiles] = field(default_factory=dict)
    sky: SkyFile | None = None
    credits: list[Credit] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


class _AssetError(Exception):
    """素材を取れなかった（理由は注意に出す）。"""


def _pick(files: dict, spec: AssetSpec) -> dict[str, dict]:
    """files の答えから、取るファイル（道具の中の名前 → {url, md5}）を選ぶ。"""
    try:
        if spec.kind == "hdri":
            return {"hdri": files["hdri"][HDRI_RESOLUTION]["hdr"]}
        out = {}
        for key, role in _TEXTURE_MAPS.items():
            if key in files:
                out[role] = files[key][TEXTURE_RESOLUTION]["jpg"]
        if "color" not in out:
            raise KeyError("Diffuse")
        return out
    except (KeyError, TypeError) as e:
        raise _AssetError(f"{spec.asset_id} のファイル一覧に {e} がありません") from e


def _download(spec: AssetSpec, folder: Path, fetch: Fetch) -> dict:
    """素材を取って folder に置き、info.json の中身を返す。"""
    try:
        info = json.loads(fetch(f"{API}/info/{spec.asset_id}"))
        files = json.loads(fetch(f"{API}/files/{spec.asset_id}"))
    except (OSError, ValueError) as e:
        raise _AssetError(f"{spec.asset_id} の情報を取れません（通信できません: {e}）") from e
    folder.mkdir(parents=True, exist_ok=True)
    placed: dict[str, str] = {}
    for role, entry in _pick(files, spec).items():
        url = entry["url"]
        name = url.rsplit("/", 1)[-1]
        if not _SAFE_NAME.fullmatch(name):
            raise _AssetError(f"{spec.asset_id} のファイル名 {name!r} が使えない文字を含みます")
        try:
            data = fetch(url)
        except OSError as e:
            raise _AssetError(f"{name} を取れません（通信できません: {e}）") from e
        want = entry.get("md5")
        if want and hashlib.md5(data).hexdigest() != want:
            raise _AssetError(f"{name} の md5 が合いません（取り直してください）")
        tmp = folder / (name + ".part")
        tmp.write_bytes(data)
        os.replace(tmp, folder / name)
        placed[role] = name
    authors = info.get("authors") or {}
    record = {
        "asset_id": spec.asset_id,
        "name": info.get("name") or spec.asset_id,
        "authors": sorted(authors) if isinstance(authors, dict) else list(authors),
        "files": placed,
    }
    if spec.kind == "hdri":
        sun = find_sun(folder / placed["hdri"])
        record["sun"] = {
            "u": sun.u,
            "elevation_deg": sun.elevation_deg,
            "peak": sun.peak,
            "sky_median": sun.sky_median,
        }
    write_text_atomic(folder / INFO, json.dumps(record, ensure_ascii=False, indent=1))
    return record


def cached_record(folder: Path) -> dict | None:
    """取り置きの info.json。なければ・ファイルが欠けていれば None。"""
    try:
        record = json.loads((folder / INFO).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if all((folder / n).is_file() for n in record.get("files", {}).values()):
        return record
    return None


def _credit(spec: AssetSpec, record: dict) -> Credit:
    return Credit(
        asset_id=spec.asset_id,
        name=record["name"],
        authors=tuple(record["authors"]),
        license=LICENSE,
        url=PAGE + spec.asset_id,
    )


def ensure_assets(
    textures: Iterable[str],
    sky: bool,
    cache: Path,
    *,
    offline: bool = False,
    fetch: Fetch = fetch_url,
) -> Assets:
    """使う質感と空を、取り置きから出す。なければ取ってくる（offline なら取りに行かない）。"""
    out = Assets()
    wanted = [TEXTURES[t] for t in sorted(set(textures))]
    if sky:
        wanted.append(SKY)
    for spec in wanted:
        folder = cache / spec.asset_id
        record = cached_record(folder)
        if record is None and offline:
            out.notes.append(
                f"素材 {spec.key}（Poly Haven {spec.asset_id}）が取り置きになく、通信しない指定なので、"
                f"{'空はグラデーション' if spec.kind == 'hdri' else '色だけ'}にしました"
            )
            continue
        if record is None:
            log.info("素材を取りに行きます: %s", spec.asset_id)
            try:
                record = _download(spec, folder, fetch)
            except _AssetError as e:
                out.notes.append(
                    f"素材 {spec.key} を使えません: {e}。"
                    f"{'空はグラデーション' if spec.kind == 'hdri' else '色だけ'}にしました"
                )
                continue
        files = {role: folder / n for role, n in record["files"].items()}
        if spec.kind == "hdri":
            s = record["sun"]
            out.sky = SkyFile(files["hdri"], SunSpot(**s))
        else:
            out.textures[spec.key] = TextureFiles(
                files["color"], files.get("height"), float(spec.size_m or 1.0)
            )
        out.credits.append(_credit(spec, record))
    return out
