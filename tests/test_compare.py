"""compare（並べ図）のテスト。spec「compare」の決まりと事故を1つずつ確かめる。"""

import json

import numpy as np
import pytest

from massing_render.compare import (
    COMPARE_DIR,
    MARKER,
    CompareError,
    compare_folders,
    compare_images,
    default_out,
)
from massing_render.imaging import read_rgb, write_rgb
from massing_render.render.outputs import Manifest, write_manifest


def _img(path, color, size=(40, 30)):
    w, h = size
    write_rgb(path, np.full((h, w, 3), color, np.uint8))


def _render_dir(root, name, cameras, named=()):
    d = root / name
    d.mkdir()
    for c in cameras:
        _img(d / f"{c}.png", (100, 120, 140))
    for c in named:
        _img(d / f"{c}_named.png", (0, 140, 255))
    write_manifest(d, Manifest(list(cameras), ["body"], list(named)))
    return d


def test_カメラごとに前と今を左右に並べる(tmp_path):
    before = _render_dir(tmp_path, "v1", ["eye", "aerial"])
    after = _render_dir(tmp_path, "v2", ["eye", "aerial"])
    r = compare_folders(before, after, default_out(after))
    assert sorted(p.name for p in r.files) == ["aerial_compare.png", "eye_compare.png"]
    img = read_rgb(r.files[0])
    # 左右に並べ、上に見出しの帯がある
    assert img.shape[1] > 2 * 40 and img.shape[0] > 30
    assert r.titles["eye_compare.png"] == ("前: v1", "今: v2")


def test_名前つきどうしも並べ_名前つきがない側は見出しに名前なし(tmp_path):
    before = _render_dir(tmp_path, "v1", ["eye"])
    after = _render_dir(tmp_path, "v2", ["eye"], named=["eye"])
    r = compare_folders(before, after, default_out(after))
    assert "eye_named_compare.png" in [p.name for p in r.files]
    assert r.titles["eye_named_compare.png"] == ("前: v1（名前なし）", "今: v2")


def test_大文字小文字だけ違うカメラは同じカメラとして並べる(tmp_path):
    before = _render_dir(tmp_path, "v1", ["Eye"])
    after = _render_dir(tmp_path, "v2", ["eye"])
    r = compare_folders(before, after, default_out(after))
    assert [p.name for p in r.files] == ["eye_compare.png"]


def test_片方にしかないカメラは注意(tmp_path):
    before = _render_dir(tmp_path, "v1", ["eye", "old"])
    after = _render_dir(tmp_path, "v2", ["eye", "new"])
    r = compare_folders(before, after, default_out(after))
    assert [p.name for p in r.files] == ["eye_compare.png"]
    assert any("old" in n for n in r.notes) and any("new" in n for n in r.notes)


def test_既定の出力先は書き出しフォルダの中の専用フォルダ(tmp_path):
    after = _render_dir(tmp_path, "v2", ["eye"])
    assert default_out(after) == after / COMPARE_DIR


def test_出力先が書き出しフォルダ自身なら止める(tmp_path):
    before = _render_dir(tmp_path, "v1", ["eye"])
    after = _render_dir(tmp_path, "v2", ["eye"])
    for out in (after, before):
        with pytest.raises(CompareError, match="書き出しフォルダ"):
            compare_folders(before, after, out)


def test_画像どうしも並べる(tmp_path):
    photos = tmp_path / "docs"
    photos.mkdir()
    _img(photos / "photo.jpg", (90, 90, 90), (60, 40))
    render = _render_dir(tmp_path, "v2", ["eye"])
    # 書き出しフォルダ（記録がある）の中の専用フォルダには書ける
    r = compare_images(photos / "photo.jpg", render / "eye.png", default_out(render))
    assert [p.name for p in r.files] == ["eye_vs_photo.png"]
    assert r.titles["eye_vs_photo.png"] == ("前: photo.jpg", "今: eye.png")
    # 高さをそろえる
    assert read_rgb(r.files[0]).shape[0] >= 40


def test_出力先が元の絵の所なら止める_資料フォルダに書かない(tmp_path):
    photos = tmp_path / "docs"
    photos.mkdir()
    _img(photos / "photo.jpg", (90, 90, 90))
    _img(tmp_path / "eye.png", (100, 120, 140))
    for out in (photos, photos / "cmp", tmp_path):
        with pytest.raises(CompareError, match="元の絵"):
            compare_images(photos / "photo.jpg", tmp_path / "eye.png", out)


def test_BUG013回帰_写真が資料フォルダの下のフォルダにあっても資料フォルダに書かない(
    tmp_path, monkeypatch
):
    from massing_render.workdir import ENV_WORKDIR

    work = tmp_path / "work"
    monkeypatch.setenv(ENV_WORKDIR, str(work))
    docs = tmp_path / "docs"
    (docs / "photos").mkdir(parents=True)
    _img(docs / "photos" / "photo.jpg", (90, 90, 90))
    (tmp_path / "render").mkdir()
    _img(tmp_path / "render" / "eye.png", (100, 120, 140))
    (work / "office").mkdir(parents=True)
    (work / "office" / "documents.yaml").write_text(
        f'folder: "{docs.as_posix()}"\ndocuments: []\n', encoding="utf-8"
    )
    with pytest.raises(CompareError, match="資料フォルダ"):
        compare_images(docs / "photos" / "photo.jpg", tmp_path / "render" / "eye.png", docs / "cmp")
    r = compare_images(
        docs / "photos" / "photo.jpg", tmp_path / "render" / "eye.png", tmp_path / "cmp"
    )
    assert r.files


# --- 作り直しの片付け --------------------------------------------------------------


def test_作り直すとき前に作って今回作らない並べ図を片付ける(tmp_path):
    before = _render_dir(tmp_path, "v1", ["eye", "aerial"])
    after = _render_dir(tmp_path, "v2", ["eye", "aerial"])
    out = default_out(after)
    compare_folders(before, after, out)
    (out / "memo.png").write_bytes(b"placed by a person")
    (after / "aerial.png").unlink()  # 今回は aerial がない
    r = compare_folders(before, after, out)
    assert sorted(p.name for p in out.iterdir()) == [MARKER, "eye_compare.png", "memo.png"]
    assert any("aerial_compare.png" in n for n in r.notes)


def test_途中で失敗しても作った分と残した分を印に書く(tmp_path, monkeypatch):
    from massing_render import compare

    before = _render_dir(tmp_path, "v1", ["a", "b"])
    after = _render_dir(tmp_path, "v2", ["a", "b"])
    out = default_out(after)
    compare_folders(before, after, out)
    real = compare.side_by_side
    calls = []

    def flaky(*args, **kw):
        calls.append(1)
        if len(calls) == 2:
            raise OSError("書けません（テスト）")
        return real(*args, **kw)

    monkeypatch.setattr(compare, "side_by_side", flaky)
    with pytest.raises(OSError):
        compare_folders(before, after, out)
    marker = json.loads((out / MARKER).read_text(encoding="utf-8"))
    assert marker["made"] == ["a_compare.png"]
    assert marker["kept"] == ["b_compare.png"]
    # 次に作り直すときは、残した分も片付けの対象になる
    monkeypatch.setattr(compare, "side_by_side", real)
    (after / "b.png").unlink()
    compare_folders(before, after, out)
    assert not (out / "b_compare.png").exists()


def test_BUG011回帰_画像どうしとフォルダどうしの並べ図が互いを消さない(tmp_path):
    # 同じ compare/ に作ると、フォルダどうしの作り直しが画像どうしの並べ図を「前に作って今回作らない」として消した。
    # 2枚目の写真と並べると、1枚目の写真との並べ図も消えた
    before = _render_dir(tmp_path, "v1", ["eye", "aerial"])
    after = _render_dir(tmp_path, "v2", ["eye", "aerial"])
    out = default_out(after)
    (tmp_path / "photos").mkdir()
    _img(tmp_path / "photos" / "site.jpg", (90, 90, 90))
    _img(tmp_path / "photos" / "site2.jpg", (60, 60, 60))
    compare_images(tmp_path / "photos" / "site.jpg", after / "eye.png", out)
    compare_images(tmp_path / "photos" / "site2.jpg", after / "eye.png", out)
    assert (out / "eye_vs_site.png").is_file() and (out / "eye_vs_site2.png").is_file()
    compare_folders(before, after, out)
    (after / "aerial.png").unlink()  # 作り直しでカメラが減る
    r = compare_folders(before, after, out)
    assert sorted(p.name for p in out.iterdir()) == sorted(
        [MARKER, "eye_compare.png", "eye_vs_site.png", "eye_vs_site2.png"]
    )
    assert any("aerial_compare.png" in n for n in r.notes)


# --- コマンド -----------------------------------------------------------------------------


def test_コマンド_フォルダどうしを並べ_既定は今の版の中の専用フォルダ(tmp_path, capsys):
    from massing_render.cli import main

    before = _render_dir(tmp_path, "v1", ["eye"])
    after = _render_dir(tmp_path, "v2", ["eye"])
    assert main(["compare", str(before), str(after)]) == 0
    assert (after / COMPARE_DIR / "eye_compare.png").is_file()
    assert "eye_compare.png" in capsys.readouterr().out


def test_コマンド_画像どうしは出力先が決まらなければ指定を求める(tmp_path, capsys):
    from massing_render.cli import main

    docs = tmp_path / "docs"
    docs.mkdir()
    _img(docs / "photo.png", (90, 90, 90))
    _img(docs / "pers.png", (80, 80, 80))
    assert main(["compare", str(docs / "photo.png"), str(docs / "pers.png")]) == 2
    assert "--out" in capsys.readouterr().err
    out = tmp_path / "cmp"
    assert (
        main(["compare", str(docs / "photo.png"), str(docs / "pers.png"), "--out", str(out)]) == 0
    )
    assert (out / "pers_vs_photo.png").is_file()


def test_コマンド_フォルダと画像は並べられない(tmp_path, capsys):
    from massing_render.cli import main

    after = _render_dir(tmp_path, "v2", ["eye"])
    assert main(["compare", str(after / "eye.png"), str(after)]) == 2
    assert "フォルダどうし" in capsys.readouterr().err


def test_BUG009回帰_空の画像を並べようとしたら2で止める(tmp_path, capsys):
    from massing_render.cli import main

    (tmp_path / "pics").mkdir()
    a, b = tmp_path / "pics" / "a.png", tmp_path / "pics" / "z.png"
    write_rgb(a, np.zeros((20, 30, 3), np.uint8))
    b.write_bytes(b"")
    assert main(["compare", str(b), str(a), "--out", str(tmp_path / "o")]) == 2
    assert "画像として読めません" in capsys.readouterr().err
