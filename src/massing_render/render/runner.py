"""Blender を画面なしで動かす。

    blender -b --factory-startup --python-exit-code 1 --python build_scene.py -- scene.json 出力先

- Blender の場所は環境変数 ``MASSING_RENDER_BLENDER``。なければ決まった場所を探し、新しい版を使う
- ``--factory-startup`` で、その PC の Blender の設定やアドオンに左右されないようにする
- Blender の出力（標準出力と標準エラー）は ``blender.log`` に全部残す。失敗したら最後の数行を見せる
- Blender 側のスクリプトは、書き出した画像の一覧を ``render_result.json`` に書く。前の回の結果を
  読まないよう、呼ぶ前に消す
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

ENV_BLENDER = "MASSING_RENDER_BLENDER"
SCRIPT = Path(__file__).with_name("blender") / "build_scene.py"
RESULT = "render_result.json"
LOG = "blender.log"
#: 書き出しの時間の上限 [秒]
TIMEOUT = 3600
#: 失敗したときに見せるログの行数
TAIL = 15

_VERSION = re.compile(r"Blender (\d+)\.(\d+)(?:\.(\d+))?")


class BlenderError(Exception):
    """Blender が見つからない・失敗した。"""


@dataclass(frozen=True)
class RenderOutput:
    """Blender で書き出したもの。"""

    images: list[Path]
    blend: Path | None
    device: str
    blender_version: str
    seconds: float
    log: Path
    #: 部品ごとの色分けの絵（カメラの順）
    ids_images: list[Path] = field(default_factory=list)


def parse_version(text: str) -> tuple[int, int, int] | None:
    """'Blender 5.3.1' のような文字列から版を読む。"""
    m = _VERSION.search(text)
    if m is None:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)


def _candidates() -> list[Path]:
    """決まった場所にある Blender。"""
    out: list[Path] = []
    if sys.platform == "win32":
        for root in {os.environ.get("PROGRAMFILES", r"C:\Program Files"), r"C:\Program Files"}:
            out += sorted(Path(root, "Blender Foundation").glob("Blender*/blender.exe"))
    elif sys.platform == "darwin":
        out += [Path("/Applications/Blender.app/Contents/MacOS/Blender")]
    return [p for p in out if p.is_file()]


def _folder_version(p: Path) -> tuple[int, ...]:
    m = re.search(r"(\d+)\.(\d+)", p.parent.name)
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def find_blender() -> Path | None:
    """Blender の場所。環境変数 → 決まった場所（新しい版）→ PATH の順に探す。なければ None。"""
    env = os.environ.get(ENV_BLENDER)
    if env:
        p = Path(env)
        if not p.is_file():
            raise BlenderError(f"環境変数 {ENV_BLENDER} の Blender が見つかりません: {p}")
        return p
    found = _candidates()
    if found:
        return max(found, key=_folder_version)
    which = shutil.which("blender")
    return Path(which) if which else None


def blender_version(blender: Path, timeout: float = 60) -> str:
    """``blender -b --version`` の1行目。"""
    p = subprocess.run(
        [str(blender), "-b", "--factory-startup", "--version"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )
    for line in p.stdout.splitlines():
        if parse_version(line):
            return line.strip()
    raise BlenderError(f"Blender の版を読めません: {blender}")


def blender_command(blender: Path, scene: Path, out: Path) -> list[str]:
    """Blender を呼ぶコマンド。"""
    return [
        str(blender),
        "-b",
        "--factory-startup",
        "--python-exit-code",
        "1",
        "--python",
        str(SCRIPT),
        "--",
        str(scene),
        str(out),
    ]


def _tail(text: str) -> str:
    return "\n".join(text.rstrip().splitlines()[-TAIL:])


def run_blender(blender: Path, scene: Path, out: Path, *, timeout: float = TIMEOUT) -> RenderOutput:
    """Blender で scene.json を書き出す。失敗したら BlenderError。"""
    result_path = out / RESULT
    log_path = out / LOG
    result_path.unlink(missing_ok=True)
    cmd = blender_command(blender, scene, out)
    log.info("Blender を動かします: %s", " ".join(cmd))
    start = time.perf_counter()
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    try:
        p = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            env=env,
        )
    except subprocess.TimeoutExpired as e:
        partial = e.output or ""
        if isinstance(partial, bytes):
            partial = partial.decode("utf-8", "replace")
        log_path.write_text(partial, encoding="utf-8")
        raise BlenderError(
            f"Blender が {timeout:g} 秒の時間の上限までに終わりませんでした。ログ: {log_path}"
        ) from e
    log_path.write_text(p.stdout or "", encoding="utf-8")
    if p.returncode != 0:
        raise BlenderError(
            f"Blender が失敗しました（終わりの番号 {p.returncode}）。ログ: {log_path}\n"
            f"{_tail(p.stdout or '')}"
        )
    if not result_path.is_file():
        raise BlenderError(f"Blender が {RESULT} を書きませんでした。ログ: {log_path}")
    data = json.loads(result_path.read_text(encoding="utf-8"))
    images = [out / i["file"] for i in data.get("images", [])]
    missing = [i.name for i in images if not i.is_file()]
    if missing:
        raise BlenderError(f"Blender が書いたはずの画像がありません: {', '.join(missing)}")
    blend = out / data["blend"] if data.get("blend") else None
    return RenderOutput(
        images=images,
        blend=blend if blend and blend.is_file() else None,
        device=str(data.get("device", "")),
        blender_version=str(data.get("blender_version", "")),
        seconds=float(data.get("seconds", time.perf_counter() - start)),
        log=log_path,
        ids_images=[out / i["file"] for i in data.get("ids", []) if (out / i["file"]).is_file()],
    )
