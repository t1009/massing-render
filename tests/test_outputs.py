"""出力フォルダの片付けのテスト。spec「出力フォルダの片付け」の事故を1つずつ再現する。

同じフォルダに書き出し直すとき、古い絵が新しい名前で読まれる・本番の絵が消える、という事故を防ぐ。
"""

import os

import pytest

from massing_render.render import outputs
from massing_render.render.outputs import (
    ASIDE_DIR,
    Manifest,
    SetAside,
    read_manifest,
    remove_stale,
    write_manifest,
)

PARTS = ["body", "sign0"]
KINDS = ("_named", "_ids", "_mask")


def _render_set(out, cam, text="old"):
    """前の回に書き出したカメラ1つ分の絵（本番と作業用）。"""
    (out / f"{cam}.png").write_text(f"{text} main", encoding="utf-8")
    for k in KINDS:
        (out / f"{cam}{k}.png").write_text(f"{text}{k}", encoding="utf-8")


def _names(out):
    return sorted(p for p in os.listdir(out) if p != ASIDE_DIR)


def _rewrite(path):
    """Blender が本番の絵を書き換えた（中身の長さも変わる）。"""
    path.write_text("new main, longer than before", encoding="utf-8")


# --- 記録 ---------------------------------------------------------------------


def test_記録を読み書きする(tmp_path):
    assert read_manifest(tmp_path) is None
    assert write_manifest(tmp_path, Manifest(["eye"], PARTS, ["eye"])) is None
    m = read_manifest(tmp_path)
    assert m == Manifest(["eye"], PARTS, ["eye"])


def test_壊れた記録は記録なしとして扱う(tmp_path):
    (tmp_path / outputs.MANIFEST).write_text("{壊れた", encoding="utf-8")
    assert read_manifest(tmp_path) is None


def test_記録を書けなくても止めず注意にする(tmp_path, monkeypatch):
    def fail(path, text):
        raise OSError("書けません")

    monkeypatch.setattr(outputs, "write_text_atomic", fail)
    note = write_manifest(tmp_path, Manifest(["eye"], PARTS))
    assert note is not None and "記録" in note


# --- 今回ないカメラ ------------------------------------------------------------


def test_前にあって今回ないカメラの絵を消す(tmp_path):
    _render_set(tmp_path, "eye")
    _render_set(tmp_path, "aerial")
    (tmp_path / "photo.png").write_text("資料ではない別の絵", encoding="utf-8")
    removed = remove_stale(tmp_path, Manifest(["eye", "aerial"], PARTS), ["eye"])
    assert sorted(p.name for p in removed) == [
        "aerial.png",
        "aerial_ids.png",
        "aerial_mask.png",
        "aerial_named.png",
    ]
    assert _names(tmp_path) == [
        "eye.png",
        "eye_ids.png",
        "eye_mask.png",
        "eye_named.png",
        "photo.png",
    ]


def test_大文字小文字だけ違うカメラは今回もあるとみなす(tmp_path):
    _render_set(tmp_path, "eye")
    assert remove_stale(tmp_path, Manifest(["Eye"], PARTS), ["eye"]) == []


def test_記録がなければ何も消さない(tmp_path):
    _render_set(tmp_path, "aerial")
    assert remove_stale(tmp_path, None, ["eye"]) == []


# --- 作業用の画像を退ける・戻す --------------------------------------------------


def test_書き出す前に作業用の画像を消さず脇へ退ける(tmp_path):
    _render_set(tmp_path, "eye")
    aside = SetAside.prepare(tmp_path, Manifest(["eye"], PARTS), ["eye"], PARTS)
    # 書き出しのあいだ、出力フォルダには本番の絵だけ（古い名前つきが新しい絵と並ばない）
    assert _names(tmp_path) == ["eye.png"]
    assert len(list((tmp_path / ASIDE_DIR).rglob("*.png"))) == 3
    aside.discard()
    assert not (tmp_path / ASIDE_DIR).exists()


def test_失敗したら_名前が同じで本番の絵が書き換わっていないものだけ戻す(tmp_path):
    _render_set(tmp_path, "eye")
    _render_set(tmp_path, "aerial")
    prev = Manifest(["eye", "aerial"], PARTS)
    aside = SetAside.prepare(tmp_path, prev, ["eye", "aerial"], PARTS)
    _rewrite(tmp_path / "eye.png")  # eye は書き換わったところで Blender が止まった
    notes = aside.restore()
    assert _names(tmp_path) == [
        "aerial.png",
        "aerial_ids.png",
        "aerial_mask.png",
        "aerial_named.png",
        "eye.png",
    ]
    # 戻した絵は前の中身のまま
    assert (tmp_path / "aerial_named.png").read_text(encoding="utf-8") == "old_named"
    assert any("eye" in n for n in notes)
    assert not (tmp_path / ASIDE_DIR).exists()


def test_名前の一覧が変わったら_失敗しても名前つきと色分けを戻さない(tmp_path):
    # 番号と名前の対応が変わったので、前の色分けから引くと別の部品の名前が出る
    _render_set(tmp_path, "eye")
    aside = SetAside.prepare(tmp_path, Manifest(["eye"], PARTS), ["eye"], [*PARTS, "canopy"])
    aside.restore()
    # 建物の範囲は名前と関係ないので、本番の絵が書き換わっていなければ戻す
    assert _names(tmp_path) == ["eye.png", "eye_mask.png"]


def test_記録がなければ_失敗しても名前つきと色分けを戻さない(tmp_path):
    _render_set(tmp_path, "eye")
    aside = SetAside.prepare(tmp_path, None, ["eye"], PARTS)
    aside.restore()
    assert _names(tmp_path) == ["eye.png", "eye_mask.png"]


def test_書き出せたら退けた作業用の画像は捨てる(tmp_path):
    _render_set(tmp_path, "eye")
    aside = SetAside.prepare(tmp_path, Manifest(["eye"], PARTS), ["eye"], PARTS)
    _rewrite(tmp_path / "eye.png")
    aside.discard()
    assert _names(tmp_path) == ["eye.png"]


# --- 大文字小文字だけの改名 ----------------------------------------------------------


def test_大文字小文字だけの改名では前の表記の絵を退けてから書く(tmp_path):
    # Windows では eye.png を書いても、前の Eye.png の表記のまま残る
    _render_set(tmp_path, "Eye")
    aside = SetAside.prepare(tmp_path, Manifest(["Eye"], PARTS), ["eye"], PARTS)
    assert _names(tmp_path) == []
    (tmp_path / "eye.png").write_text("new main", encoding="utf-8")
    aside.discard()
    assert _names(tmp_path) == ["eye.png"]


def test_大文字小文字だけの改名で失敗したら前の絵を戻す(tmp_path):
    _render_set(tmp_path, "Eye")
    aside = SetAside.prepare(tmp_path, Manifest(["Eye"], PARTS), ["eye"], PARTS)
    aside.restore()
    assert _names(tmp_path) == ["Eye.png", "Eye_ids.png", "Eye_mask.png", "Eye_named.png"]


def test_記録がなくても大文字小文字だけ違う本番の絵を退ける(tmp_path):
    (tmp_path / "EYE.png").write_text("old", encoding="utf-8")
    aside = SetAside.prepare(tmp_path, None, ["eye"], PARTS)
    assert _names(tmp_path) == []
    aside.restore()
    assert _names(tmp_path) == ["EYE.png"]


# --- 途中で止まった跡 ----------------------------------------------------------------


def test_前の書き出しが途中で止まった跡は消さずに注意する(tmp_path):
    left = tmp_path / ASIDE_DIR / "old-run"
    left.mkdir(parents=True)
    (left / "eye_named.png").write_text("x", encoding="utf-8")
    _render_set(tmp_path, "eye")
    aside = SetAside.prepare(tmp_path, Manifest(["eye"], PARTS), ["eye"], PARTS)
    assert any(ASIDE_DIR in n for n in aside.notes)
    aside.discard()
    assert (left / "eye_named.png").is_file()


def test_BUG012回帰_カメラに関係のない作業用らしい名前の絵は消さない(tmp_path):
    # 書き出しフォルダ（intake の一覧やひな形もある）に人が置いた site_mask.png などを、
    # 作業用の画像の名前の形だというだけで退け、書き出せた後に消した
    _render_set(tmp_path, "eye")
    for name in ("site_mask.png", "memo_named.png", "old_ids.png"):
        (tmp_path / name).write_bytes(b"placed by a person")
    prev = Manifest(["eye"], PARTS, ["eye"])
    aside = SetAside.prepare(tmp_path, prev, ["eye"], PARTS)
    aside.discard()  # 書き出せた
    names = os.listdir(tmp_path)
    for name in ("site_mask.png", "memo_named.png", "old_ids.png"):
        assert name in names, f"{name} が消えた"
    assert "eye_named.png" not in names  # カメラの作業用の画像は今までどおり退けて捨てる


def test_前の記録のカメラの作業用の画像は退ける(tmp_path):
    # 今回なくしたカメラ（side）の古い作業用の画像は、名前を取り違えないよう今までどおり退ける
    _render_set(tmp_path, "side")
    aside = SetAside.prepare(tmp_path, Manifest(["side"], PARTS, ["side"]), ["eye"], PARTS)
    aside.discard()
    assert not [n for n in os.listdir(tmp_path) if n.startswith("side_")]


@pytest.mark.parametrize("name", ["eye_named.png.tmp.png", "notes.txt"])
def test_作業用の画像でないものは退けない(tmp_path, name):
    (tmp_path / name).write_text("x", encoding="utf-8")
    SetAside.prepare(tmp_path, None, ["eye"], PARTS)
    assert name in os.listdir(tmp_path)
