"""doctor: この PC で動かせるかを確かめ、NG・注意・OK で出す。

確かめること: Python の版、必要な部品、Blender の場所と版、出力先に書けるか、通信できるか、素材の取り置き。
NG があれば render は書き出せない。注意は、書き出せるが見た目が落ちる・試していない、という意味。
"""

from __future__ import annotations

import importlib.metadata
import sys
import tempfile
from dataclasses import dataclass

from massing_render.assets.catalog import API, SKY, TEXTURES
from massing_render.assets.polyhaven import ENV_ASSETS, assets_dir, cached_record, fetch_url
from massing_render.check.findings import Level
from massing_render.render.runner import (
    ENV_BLENDER,
    BlenderError,
    blender_version,
    find_blender,
    parse_version,
)
from massing_render.workdir import ENV_WORKDIR, OutputDirError, output_dir, workdir_root

#: 動かす Python の版の下限
MIN_PYTHON = (3, 12)
#: 試した Blender の版と、それより古いと注意を出す版（4.0 でマテリアルの入力名が大きく変わった）
TESTED_BLENDER = "5.3"
MIN_BLENDER = (4, 2, 0)
PACKAGES = (
    "pydantic",
    "PyYAML",
    "shapely",
    "pillow",
    "numpy",
    "opencv-python-headless",
    "pypdfium2",
    "pdfplumber",
)

_LABEL = {Level.OK: "OK", Level.WARN: "注意", Level.NG: "NG"}


@dataclass(frozen=True)
class DoctorResult:
    """確かめた1項目。"""

    item: str
    level: Level
    message: str


def _python() -> DoctorResult:
    v = sys.version_info
    text = f"{v.major}.{v.minor}.{v.micro}（{sys.executable}）"
    if (v.major, v.minor) < MIN_PYTHON:
        return DoctorResult(
            "Python", Level.NG, f"{text}。{MIN_PYTHON[0]}.{MIN_PYTHON[1]} 以上が要ります"
        )
    return DoctorResult("Python", Level.OK, text)


def _packages() -> DoctorResult:
    found, missing = [], []
    for name in PACKAGES:
        try:
            found.append(f"{name} {importlib.metadata.version(name)}")
        except importlib.metadata.PackageNotFoundError:
            missing.append(name)
    if missing:
        return DoctorResult(
            "部品", Level.NG, f"{'・'.join(missing)} がありません（pip install -e . で入ります）"
        )
    return DoctorResult("部品", Level.OK, "・".join(found))


def _blender() -> DoctorResult:
    try:
        path = find_blender()
    except BlenderError as e:
        return DoctorResult("Blender", Level.NG, str(e))
    if path is None:
        return DoctorResult(
            "Blender",
            Level.NG,
            f"見つかりません。Blender を入れるか、環境変数 {ENV_BLENDER} に場所を書いてください"
            "（render --scene-only までは使えます）",
        )
    try:
        line = blender_version(path)
    except (BlenderError, OSError) as e:
        return DoctorResult("Blender", Level.NG, f"{path} を動かせません: {e}")
    version = parse_version(line)
    if version is None or version < MIN_BLENDER:
        return DoctorResult(
            "Blender",
            Level.WARN,
            f"{line}（{path}）。試したのは {TESTED_BLENDER} です。"
            f"{MIN_BLENDER[0]}.{MIN_BLENDER[1]} より古いと材料の作りが合わないことがあります",
        )
    return DoctorResult("Blender", Level.OK, f"{line}（{path}）")


def _workdir() -> DoctorResult:
    root = workdir_root()
    try:
        output_dir("doctor", out=root / "doctor")
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=root):
            pass
    except OutputDirError as e:
        return DoctorResult("出力先", Level.NG, str(e))
    except OSError as e:
        return DoctorResult(
            "出力先", Level.NG, f"{root} に書けません（{e}）。環境変数 {ENV_WORKDIR} で変えられます"
        )
    return DoctorResult("出力先", Level.OK, f"{root} に書けます")


def _network(offline: bool) -> DoctorResult:
    if offline:
        return DoctorResult("通信", Level.WARN, "通信しない指定なので確かめていません")
    url = f"{API}/info/{SKY.asset_id}"
    try:
        fetch_url(url)
    except OSError as e:
        return DoctorResult(
            "通信",
            Level.WARN,
            f"Poly Haven（{API}）に届きません（{e}）。取り置きにない素材は色だけになります",
        )
    return DoctorResult("通信", Level.OK, f"Poly Haven（{API}）に届きます")


def _cache(network_ok: bool) -> DoctorResult:
    folder = assets_dir()
    specs = [*TEXTURES.values(), SKY]
    missing = [s.asset_id for s in specs if cached_record(folder / s.asset_id) is None]
    if not missing:
        return DoctorResult(
            "素材の取り置き", Level.OK, f"{len(specs)} 個そろっています（{folder}）"
        )
    text = f"{folder} に {len(missing)} 個ありません（{'・'.join(missing)}）"
    if network_ok:
        return DoctorResult("素材の取り置き", Level.OK, f"{text}。初めの render で取ってきます")
    return DoctorResult(
        "素材の取り置き",
        Level.WARN,
        f"{text}。通信できないので、その素材は色だけ・空はグラデーションになります"
        f"（環境変数 {ENV_ASSETS} で取り置きの場所を変えられます）",
    )


def checks(*, offline: bool) -> list[DoctorResult]:
    """全部の項目を確かめる。"""
    net = _network(offline)
    return [_python(), _packages(), _blender(), _workdir(), net, _cache(net.level is Level.OK)]


def run_doctor(*, offline: bool) -> int:
    """確かめて表を出す。NG があれば 1、なければ 0。"""
    results = checks(offline=offline)
    for r in results:
        print(f"[{_LABEL[r.level]}] {r.item}: {r.message}")
    worst = max(r.level for r in results)
    print(f"doctor: {_LABEL[worst]}")
    return 1 if worst is Level.NG else 0
