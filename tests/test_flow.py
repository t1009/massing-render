"""通しのテスト（Blender なし）。人の作業の順に、コマンドをつないで動かす。

資料フォルダ → intake（一覧）→ 人が条件ファイルを書く → check（読んでいない資料は NG）
→ 人が資料を読んで一覧を直す → check → render --scene-only → pdf で図面の高さを読み、条件ファイルと比べる。
途中で、資料フォルダが1バイトも変わらないことも確かめる。

見本は examples/white_office（条件ファイルと、make_documents.py で作った資料）。
"""

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from massing_render.cli import main
from massing_render.workdir import ENV_WORKDIR

OFFICE = Path(__file__).resolve().parents[1] / "examples" / "white_office"


def _snapshot(folder: Path) -> dict[str, str]:
    """フォルダの中のファイルごとの SHA-256。"""
    return {
        str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


def test_資料から書き出しまでを人の作業の順に通す(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(ENV_WORKDIR, str(tmp_path / "work"))
    docs = tmp_path / "資料"
    shutil.copytree(OFFICE / "documents", docs)
    before = _snapshot(docs)
    work = tmp_path / "work" / "white_office"  # 条件ファイルの name と同じ名前にする

    # 1. intake: 資料フォルダから一覧を作る。読んだかどうかは人が決めるので、全部「読んでいない」
    assert main(["intake", str(docs), "--name", "white_office"]) == 0
    index = work / "documents.yaml"
    text = index.read_text(encoding="utf-8")
    assert text.count("read: false") == 7
    assert "read: true" not in text

    # 2. 人が条件ファイルを書く（ひな形の代わりに見本を置く）。一覧はまだ「読んでいない」
    shutil.copy(OFFICE / "site.yaml", work / "site.yaml")
    capsys.readouterr()
    assert main(["check", str(work / "site.yaml")]) == 1
    out = capsys.readouterr().out
    assert "読んでいない資料" in out

    # 3. 人が資料を読んで一覧を直す。地図（MAP-11）は出典つきで足した、とする
    text = text.replace("read: false", "read: true")
    text += (
        "  - {id: MAP-11, title: 地図の写し, kind: map, use: presentation, read: true,"
        " file: map/MAP-11.png}\n"
    )
    index.write_text(text, encoding="utf-8")
    capsys.readouterr()
    assert main(["check", str(work / "site.yaml")]) == 0
    out = capsys.readouterr().out
    assert "NG 0" in out

    # 4. render --scene-only: Blender に渡す scene.json まで書く
    assert main(["render", str(work / "site.yaml"), "--scene-only"]) == 0
    scene = json.loads((work / "scene.json").read_text(encoding="utf-8"))
    assert scene["cameras"], "カメラがない"

    # 5. pdf: 根拠に書いた南立面図（A-21）から高さを読み、条件ファイルの値（19.5 m）と比べる
    capsys.readouterr()
    assert main(["pdf", str(docs / "drawings" / "A-21.pdf"), "--box", "60,50,300,200"]) == 0
    (out,) = (tmp_path / "work" / "pdf").glob("A-21_*_p1")
    data = json.loads((out / "pdf.json").read_text(encoding="utf-8"))
    rows = {round(ln["pos"], 2): ln for ln in data["lines"] if ln["orient"] == "h"}
    gl, rfl = rows[70.0], rows[167.5]
    assert (rfl["pos"] - gl["pos"]) * data["scale"] / 1000 == pytest.approx(19.5)

    # 資料フォルダは1バイトも変わらない（一覧・ひな形・書き出し・図面の読み取りはどれも作業フォルダに）
    assert _snapshot(docs) == before
