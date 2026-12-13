"""出力フォルダの片付け（spec「出力フォルダの片付け」）。

同じフォルダに書き出し直すとき、古い絵が新しい名前で読まれる・本番の絵が消える、という事故を防ぐ。

- 書き出せたときだけ、カメラと部品の名前の一覧を記録（render_manifest.json）に書く。書けなくても止めない
- 前に書き出せたときにあって今回ないカメラの絵は、書き出せた後に消す
- 作業用の画像（名前つき・色分け・建物の範囲）は、書き出す前に消さず ``_work/<回>/`` へ退ける。
  書き出せたら捨て、失敗したら「名前の一覧が同じで、そのカメラの本番の絵が書き換わっていないもの」だけ戻す。
  建物の範囲は名前と関係ないので、本番の絵が書き換わっていなければ戻す
- カメラ名は大文字小文字をそろえて比べる。大文字小文字だけの改名では、前の表記の本番の絵も退ける
  （Windows では eye.png を書いても、前の Eye.png の表記のまま残るため）。失敗したら戻す
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import shutil
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

from massing_render.fileio import write_text_atomic
from massing_render.naming import fold

log = logging.getLogger(__name__)

MANIFEST = "render_manifest.json"
MANIFEST_VERSION = 1
ASIDE_DIR = "_work"
#: 作業用の画像の接尾辞（naming.OUTPUT_SUFFIXES のうち絵のもの）
WORK_SUFFIXES = ("_named", "_ids", "_mask")
#: 名前と関係ない作業用の画像
NAME_FREE_SUFFIXES = ("_mask",)

Stamp = tuple[int, int] | None


@dataclass
class Manifest:
    """書き出せたときの記録。"""

    cameras: list[str]
    #: 色分けの番号の順の部品の名前（番号 i が parts[i - 1]）
    parts: list[str]
    #: 名前つきパースを作れたカメラ
    named: list[str] = field(default_factory=list)


def read_manifest(out: Path) -> Manifest | None:
    """記録を読む。ない・壊れているときは None（前の状態が分からない）。"""
    try:
        data = json.loads((out / MANIFEST).read_text(encoding="utf-8"))
        return Manifest(
            cameras=[str(c) for c in data["cameras"]],
            parts=[str(p) for p in data["parts"]],
            named=[str(c) for c in data.get("named", [])],
        )
    except (OSError, ValueError, KeyError, TypeError):
        return None


def write_manifest(out: Path, m: Manifest) -> str | None:
    """記録を一時ファイルに書いて置き換える。書けなければ止めず、注意の文を返す。"""
    data = {"version": MANIFEST_VERSION, **asdict(m)}
    try:
        write_text_atomic(out / MANIFEST, json.dumps(data, ensure_ascii=False, indent=1))
    except OSError as e:
        return f"書き出しの記録（{MANIFEST}）を書けませんでした（{e}）。次の片付けは前の状態が分からないものとして行います"
    return None


def main_images(folder: Path) -> dict[str, Path]:
    """フォルダの本番の絵（カメラの名前をそろえた鍵 → パス）。作業用の画像と書きかけは除く。"""
    out = {}
    for name in sorted(os.listdir(folder)):
        if not name.endswith(".png") or name.endswith(".tmp.png") or _split(name):
            continue
        out[fold(name[:-4])] = folder / name
    return out


def _split(name: str) -> tuple[str, str] | None:
    """'eye_named.png' → ('eye', '_named')。作業用の画像でなければ None。"""
    if not name.endswith(".png"):
        return None
    stem = name[:-4]
    for suffix in WORK_SUFFIXES:
        if stem.endswith(suffix) and len(stem) > len(suffix):
            return stem[: -len(suffix)], suffix
    return None


def _camera_files(out: Path, camera: str) -> list[Path]:
    """カメラの本番の絵と作業用の画像（大文字小文字をそろえて探す）。"""
    key = fold(camera)
    found = []
    for name in os.listdir(out):
        if not name.endswith(".png"):
            continue
        split = _split(name)
        stem = split[0] if split else name[:-4]
        if fold(stem) == key:
            found.append(out / name)
    return found


def remove_stale(out: Path, prev: Manifest | None, cameras: Iterable[str]) -> list[Path]:
    """前の記録にあって今回ないカメラの絵を消す（書き出せた後に呼ぶ）。消したファイルを返す。"""
    if prev is None:
        return []
    now = {fold(c) for c in cameras}
    removed = []
    for cam in prev.cameras:
        if fold(cam) in now:
            continue
        for p in _camera_files(out, cam):
            p.unlink()
            removed.append(p)
    if removed:
        log.info("今回ないカメラの絵を消しました: %s", ", ".join(p.name for p in removed))
    return removed


def _stamp(path: Path) -> Stamp:
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_size, st.st_mtime_ns)


def _main_of(out: Path, stem: str) -> Path | None:
    """stem の本番の絵（表記どおりを先に、なければ大文字小文字をそろえて）。"""
    names = [n for n in os.listdir(out) if n.endswith(".png") and _split(n) is None]
    for n in names:
        if n[:-4] == stem:
            return out / n
    for n in names:
        if fold(n[:-4]) == fold(stem):
            return out / n
    return None


@dataclass
class SetAside:
    """書き出しのあいだ脇へ退けた絵。"""

    out: Path
    folder: Path
    names_same: bool
    #: 退けた作業用の画像: (元の名前, カメラの表記, 接尾辞)
    work: list[tuple[str, str, str]] = field(default_factory=list)
    #: 大文字小文字だけの改名で退けた本番の絵の元の名前
    mains: list[str] = field(default_factory=list)
    #: 本番の絵の、退ける前の様子（カメラの表記をそろえた名前 → 大きさと更新時刻）
    stamps: dict[str, Stamp] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    @classmethod
    def prepare(
        cls, out: Path, prev: Manifest | None, cameras: Sequence[str], parts: Sequence[str]
    ) -> SetAside:
        """作業用の画像と、大文字小文字だけ違う本番の絵を退ける。"""
        root = out / ASIDE_DIR
        notes = []
        if root.exists() and any(root.iterdir()):
            notes.append(
                f"前の書き出しが途中で止まった跡（{root}）があります。中の絵は消していません。"
                "要らなければ消してください"
            )
        run = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        folder = root / f"{run}-{os.getpid()}"
        self = cls(out, folder, prev is not None and list(prev.parts) == list(parts), notes=notes)

        wanted = {fold(c): c for c in cameras}
        names = sorted(os.listdir(out))
        for name in names:
            split = _split(name)
            if split:
                main = _main_of(out, split[0])
                self.stamps.setdefault(fold(split[0]), _stamp(main) if main else None)
        for name in names:
            if not name.endswith(".png") or _split(name):
                continue
            stem = name[:-4]
            cam = wanted.get(fold(stem))
            if cam is not None and cam != stem:
                self.stamps.setdefault(fold(stem), _stamp(out / name))
                self._move(name)
                self.mains.append(name)
        # 退けるのは、前の記録のカメラと今回のカメラの作業用の画像だけ。名前の形が同じでも、
        # カメラに関係のない絵（人が置いた site_mask.png など）には触らない（BUG-012）
        known = set(wanted) | {fold(c) for c in (prev.cameras if prev else [])}
        for name in names:
            split = _split(name)
            if split and fold(split[0]) in known:
                self._move(name)
                self.work.append((name, split[0], split[1]))
        return self

    def _move(self, name: str) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        os.replace(self.out / name, self.folder / name)

    def _put_back(self, name: str) -> bool:
        if any(fold(n) == fold(name) for n in os.listdir(self.out)):
            return False  # 今回書いた絵がある。上書きしない
        os.replace(self.folder / name, self.out / name)
        return True

    def restore(self) -> list[str]:
        """書き出しに失敗したとき: 戻してよいものだけ戻し、残りは捨てる。注意の文を返す。"""
        notes = []
        for name in self.mains:
            self._put_back(name)
        dropped = []
        for name, stem, suffix in self.work:
            main = _main_of(self.out, stem)
            unchanged = main is not None and _stamp(main) == self.stamps.get(fold(stem))
            if (
                unchanged
                and (self.names_same or suffix in NAME_FREE_SUFFIXES)
                and self._put_back(name)
            ):
                continue
            dropped.append(name)
        if dropped:
            reason = (
                "部品の名前の一覧が前と同じと確かめられない"
                if not self.names_same
                else "本番の絵が書き換わった"
            )
            notes.append(
                f"書き出しに失敗したので、前の作業用の画像のうち {', '.join(dropped)} は戻しませんでした"
                f"（{reason}ため、残すと名前を取り違えます）"
            )
        self.discard()
        return notes

    def discard(self) -> None:
        """書き出せたとき: 退けたものを捨てる。"""
        if self.folder.exists():
            shutil.rmtree(self.folder)
        root = self.folder.parent
        if root.exists() and not any(root.iterdir()):
            root.rmdir()
