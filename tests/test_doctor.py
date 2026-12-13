"""doctor（導入の確認）のテスト。Blender と通信は差し替える。"""

from pathlib import Path

import pytest

from massing_render import doctor
from massing_render.assets.catalog import SKY, TEXTURES
from massing_render.check.findings import Level
from massing_render.workdir import ENV_WORKDIR


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Blender 5.3.1 が入っていて、通信できる PC。"""
    monkeypatch.setenv(ENV_WORKDIR, str(tmp_path / "work"))
    monkeypatch.setenv("MASSING_RENDER_ASSETS", str(tmp_path / "assets"))
    monkeypatch.setattr(doctor, "find_blender", lambda: Path("C:/b/blender.exe"))
    monkeypatch.setattr(doctor, "blender_version", lambda p: "Blender 5.3.1")
    calls = []

    def fetch(url):
        calls.append(url)
        return b"{}"

    monkeypatch.setattr(doctor, "fetch_url", fetch)
    return calls


def _by_item(results):
    return {r.item: r for r in results}


def test_全部そろっていればNGなし(env):
    results = doctor.checks(offline=False)
    items = _by_item(results)
    assert set(items) >= {"Python", "部品", "Blender", "出力先", "通信", "素材の取り置き"}
    assert all(r.level is not Level.NG for r in results)
    assert items["Blender"].level is Level.OK
    assert "5.3.1" in items["Blender"].message
    assert env  # 通信を確かめた


def test_Blenderがなければ_NG(env, monkeypatch):
    monkeypatch.setattr(doctor, "find_blender", lambda: None)
    r = _by_item(doctor.checks(offline=False))["Blender"]
    assert r.level is Level.NG
    assert "MASSING_RENDER_BLENDER" in r.message


def test_古いBlenderは注意(env, monkeypatch):
    monkeypatch.setattr(doctor, "blender_version", lambda p: "Blender 3.6.5")
    r = _by_item(doctor.checks(offline=False))["Blender"]
    assert r.level is Level.WARN


def test_出力先に書けなければNG(env, tmp_path, monkeypatch):
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv(ENV_WORKDIR, str(blocker / "work"))  # ファイルの下にはフォルダを作れない
    r = _by_item(doctor.checks(offline=False))["出力先"]
    assert r.level is Level.NG


def test_通信できなければ注意(env, monkeypatch):
    def fail(url):
        raise OSError("つながりません")

    monkeypatch.setattr(doctor, "fetch_url", fail)
    items = _by_item(doctor.checks(offline=False))
    assert items["通信"].level is Level.WARN
    # 取り置きもないので、素材なしで書き出すことになる
    assert items["素材の取り置き"].level is Level.WARN


def test_通信しない指定なら通信を確かめない(env):
    items = _by_item(doctor.checks(offline=True))
    assert env == []
    assert items["通信"].level is Level.WARN


def test_取り置きがそろっていればOK(env, tmp_path):
    for spec in [*TEXTURES.values(), SKY]:
        d = tmp_path / "assets" / spec.asset_id
        d.mkdir(parents=True)
        (d / "a.jpg").write_bytes(b"x")
        (d / "info.json").write_text('{"files": {"color": "a.jpg"}}', encoding="utf-8")
    r = _by_item(doctor.checks(offline=True))["素材の取り置き"]
    assert r.level is Level.OK


def test_表を出してNGがあれば1(env, monkeypatch, capsys):
    monkeypatch.setattr(doctor, "find_blender", lambda: None)
    assert doctor.run_doctor(offline=True) == 1
    out = capsys.readouterr().out
    assert "NG" in out and "Blender" in out and "注意" in out
