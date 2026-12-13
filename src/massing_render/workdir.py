"""出力先の作業フォルダ。

- 既定は ``~/massing-render-work/<物件の名前>/``。環境変数 ``MASSING_RENDER_WORKDIR`` で変えられる
- リポジトリの中と資料フォルダの中には書かない（spec の決まり7・8）
- Windows はパスの大文字小文字を区別しないので、そろえてから比べる
"""

from __future__ import annotations

import logging
import os
from collections.abc import Iterable
from pathlib import Path

import yaml

log = logging.getLogger(__name__)

ENV_WORKDIR = "MASSING_RENDER_WORKDIR"
#: intake の資料一覧のファイル名（intake.INDEX と同じ。循環 import を避けてここにも置く）
INDEX_NAME = "documents.yaml"


class OutputDirError(Exception):
    """書いてはいけない所に出力しようとしたときのエラー。"""


def workdir_root() -> Path:
    """作業フォルダの根。"""
    env = os.environ.get(ENV_WORKDIR)
    return Path(env) if env else Path.home() / "massing-render-work"


def _norm(p: Path) -> Path:
    return Path(os.path.normcase(os.path.abspath(p.expanduser())))


def is_within(child: Path, parent: Path) -> bool:
    """child が parent そのものか、その中なら True。文字列の前方一致ではなく、フォルダの単位で比べる。"""
    return _norm(child).is_relative_to(_norm(parent))


def repository_root() -> Path | None:
    """このパッケージがリポジトリから動いていれば、そのリポジトリの根。インストールされていれば None。"""
    for parent in Path(__file__).resolve().parents:
        pyproject = parent / "pyproject.toml"
        if pyproject.is_file() and 'name = "massing-render"' in pyproject.read_text(
            encoding="utf-8"
        ):
            return parent
    return None


def output_dir(
    project_name: str, *, out: Path | None = None, forbidden: Iterable[Path] = ()
) -> Path:
    """出力先を決める。書いてはいけない所なら OutputDirError。フォルダは作らない。"""
    target = Path(out) if out is not None else workdir_root() / project_name
    repo = repository_root()
    if repo is not None and is_within(target, repo):
        raise OutputDirError(
            f"出力先 {target} がリポジトリ（{repo}）の中です。"
            f"環境変数 {ENV_WORKDIR} か --out でリポジトリの外を指定してください"
        )
    for folder in forbidden:
        if is_within(target, folder):
            raise OutputDirError(
                f"出力先 {target} が資料フォルダ（{folder}）の中です。資料フォルダには書きません"
            )
    return target


def _index_folder(index: Path) -> Path | None:
    """資料一覧が指す資料フォルダ（folder:、なければ一覧のあるフォルダ）。読めなければ None。"""
    try:
        data = yaml.safe_load(index.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
        log.debug("資料一覧 %s を読めないので、守る範囲に入れません: %s", index, e)
        return None
    folder = data.get("folder") if isinstance(data, dict) else None
    if isinstance(folder, str) and folder:
        return (index.parent / folder).resolve()
    return index.parent.resolve()


def documents_folders(source: Path) -> list[Path]:
    """資料（PDF・写真）から、書いてはいけない資料フォルダを集める。

    - 資料のあるフォルダ
    - 資料のあるフォルダとその上のフォルダのうち、資料一覧（documents.yaml）があるもの（の folder:）
    - 作業フォルダの ``<名前>/documents.yaml`` のうち、folder: が資料を含むもの

    資料が資料フォルダの下のフォルダ（``資料/図面/A-21.pdf``）にあっても、資料フォルダ全体を守るため。
    """
    source = Path(source)
    found = [source.parent]
    for folder in [source.parent, *source.parent.resolve().parents]:
        index = folder / INDEX_NAME
        if index.is_file():
            target = _index_folder(index)
            if target is not None and is_within(source, target):
                found.append(target)
    root = workdir_root()
    if root.is_dir():
        for index in root.glob(f"*/{INDEX_NAME}"):
            target = _index_folder(index)
            if target is not None and is_within(source, target):
                found.append(target)
    unique: dict[Path, Path] = {}
    for f in found:
        unique.setdefault(_norm(f), f)
    return list(unique.values())
