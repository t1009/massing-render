"""出力先の作業フォルダのテスト（spec の決まり7: 決まった作業フォルダ、資料フォルダには書かない）。"""

import sys
from pathlib import Path

import pytest

from massing_render.workdir import (
    ENV_WORKDIR,
    OutputDirError,
    documents_folders,
    output_dir,
    workdir_root,
)

REPO = Path(__file__).resolve().parents[1]


def test_既定は家のフォルダの下(monkeypatch):
    monkeypatch.delenv(ENV_WORKDIR, raising=False)
    assert workdir_root() == Path.home() / "massing-render-work"


def test_環境変数で変えられる(monkeypatch, tmp_path):
    monkeypatch.setenv(ENV_WORKDIR, str(tmp_path / "work"))
    assert workdir_root() == tmp_path / "work"
    assert output_dir("roadside_store") == tmp_path / "work" / "roadside_store"


def test_指定した出力先を使う(tmp_path):
    assert output_dir("a", out=tmp_path / "x") == tmp_path / "x"


def test_リポジトリの中には書かない(monkeypatch):
    monkeypatch.setenv(ENV_WORKDIR, str(REPO / "output"))
    with pytest.raises(OutputDirError, match="リポジトリ"):
        output_dir("roadside_store")


def test_資料フォルダの中には書かない(tmp_path):
    docs = tmp_path / "materials"
    docs.mkdir()
    with pytest.raises(OutputDirError, match="資料フォルダ"):
        output_dir("a", out=docs / "out", forbidden=[docs])
    # 隣のフォルダはよい
    assert output_dir("a", out=tmp_path / "out", forbidden=[docs]) == tmp_path / "out"


def test_名前が似ているだけの隣のフォルダはよい(tmp_path):
    # materials2 は materials の中ではない（文字列の前方一致で判定しない）
    docs = tmp_path / "materials"
    assert output_dir("a", out=tmp_path / "materials2", forbidden=[docs]) == tmp_path / "materials2"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows はパスの大文字小文字を区別しない")
def test_大文字小文字だけ違う資料フォルダも止める(tmp_path):
    docs = tmp_path / "Materials"
    docs.mkdir()
    with pytest.raises(OutputDirError):
        output_dir("a", out=Path(str(docs).upper()) / "out", forbidden=[docs])


def test_資料フォルダを集める_壊れた一覧と関係のない一覧は数えない(tmp_path, monkeypatch):
    work = tmp_path / "work"
    monkeypatch.setenv(ENV_WORKDIR, str(work))
    docs = tmp_path / "docs"
    (docs / "drawings").mkdir(parents=True)
    pdf = docs / "drawings" / "A-21.pdf"
    for name, text in [
        ("broken", "folder: [\n"),  # 壊れた一覧
        ("other", f'folder: "{(tmp_path / "other").as_posix()}"\ndocuments: []\n'),
        ("office", 'folder: "../../docs"\ndocuments: []\n'),  # 一覧からの相対パス
    ]:
        (work / name).mkdir(parents=True)
        (work / name / "documents.yaml").write_text(text, encoding="utf-8")
    got = [p.resolve() for p in documents_folders(pdf)]
    assert got == [(docs / "drawings").resolve(), docs.resolve()]
