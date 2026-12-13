"""Blender の呼び出しのテスト（Blender は動かさない。subprocess を差し替える）。"""

import json
import subprocess
from pathlib import Path

import pytest

from massing_render.render import runner
from massing_render.render.runner import (
    ENV_BLENDER,
    BlenderError,
    blender_command,
    find_blender,
    parse_version,
    run_blender,
)


def _exe(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    return path


def test_環境変数のBlenderを使う(tmp_path, monkeypatch):
    exe = _exe(tmp_path / "b" / "blender.exe")
    monkeypatch.setenv(ENV_BLENDER, str(exe))
    assert find_blender() == exe


def test_環境変数のBlenderがなければ止める(tmp_path, monkeypatch):
    monkeypatch.setenv(ENV_BLENDER, str(tmp_path / "none.exe"))
    with pytest.raises(BlenderError, match=ENV_BLENDER):
        find_blender()


def test_いくつか入っていれば新しい版を使う(tmp_path, monkeypatch):
    monkeypatch.delenv(ENV_BLENDER, raising=False)
    old = _exe(tmp_path / "Blender 4.2" / "blender.exe")
    new = _exe(tmp_path / "Blender 5.10" / "blender.exe")
    mid = _exe(tmp_path / "Blender 5.3" / "blender.exe")
    monkeypatch.setattr(runner, "_candidates", lambda: [old, new, mid])
    assert find_blender() == new


def test_見つからなければNone(monkeypatch):
    monkeypatch.delenv(ENV_BLENDER, raising=False)
    monkeypatch.setattr(runner, "_candidates", lambda: [])
    monkeypatch.setattr(runner.shutil, "which", lambda name: None)
    assert find_blender() is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Blender 5.3.1\n\tbuild date: ...", (5, 3, 1)),
        ("Blender 4.2.0 LTS", (4, 2, 0)),
        ("?", None),
    ],
)
def test_版を読む(text, expected):
    assert parse_version(text) == expected


def test_呼び出しの形(tmp_path):
    cmd = blender_command(Path("b.exe"), tmp_path / "scene.json", tmp_path / "out")
    assert cmd[:3] == ["b.exe", "-b", "--factory-startup"]
    assert "--python-exit-code" in cmd
    i = cmd.index("--python")
    assert Path(cmd[i + 1]).name == "build_scene.py" and Path(cmd[i + 1]).is_file()
    assert cmd[-3:] == ["--", str(tmp_path / "scene.json"), str(tmp_path / "out")]


class _Proc:
    def __init__(self, code, out):
        self.returncode = code
        self.stdout = out


def _fake_run(out_dir: Path, code=0, result=True, images=("eye_main.png",)):
    def run(cmd, **kw):
        if result:
            for name in images:
                (out_dir / name).write_bytes(b"png")
            (out_dir / "scene.blend").write_bytes(b"blend")
            (out_dir / "render_result.json").write_text(
                json.dumps(
                    {
                        "images": [{"camera": n[:-4], "file": n} for n in images],
                        "blend": "scene.blend",
                        "device": "OPTIX",
                        "blender_version": "5.3.1",
                        "seconds": 12.5,
                    }
                ),
                encoding="utf-8",
            )
        return _Proc(code, "Blender 5.3.1\nいろいろ\nエラー: 最後の行\n")

    return run


def test_書き出しの結果を読む(tmp_path, monkeypatch):
    monkeypatch.setattr(runner.subprocess, "run", _fake_run(tmp_path))
    r = run_blender(Path("b.exe"), tmp_path / "scene.json", tmp_path)
    assert r.images == [tmp_path / "eye_main.png"]
    assert r.blend == tmp_path / "scene.blend"
    assert r.device == "OPTIX"
    assert (tmp_path / "blender.log").read_text(encoding="utf-8").startswith("Blender 5.3.1")


def test_Blenderが失敗したらログの最後を出す(tmp_path, monkeypatch):
    monkeypatch.setattr(runner.subprocess, "run", _fake_run(tmp_path, code=1, result=False))
    with pytest.raises(BlenderError) as e:
        run_blender(Path("b.exe"), tmp_path / "scene.json", tmp_path)
    assert "最後の行" in str(e.value)
    assert "blender.log" in str(e.value)


def test_時間切れ(tmp_path, monkeypatch):
    def run(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, kw["timeout"], output="途中まで")

    monkeypatch.setattr(runner.subprocess, "run", run)
    with pytest.raises(BlenderError, match="時間"):
        run_blender(Path("b.exe"), tmp_path / "scene.json", tmp_path, timeout=5)
    assert "途中まで" in (tmp_path / "blender.log").read_text(encoding="utf-8")


def test_結果にある画像がなければ止める(tmp_path, monkeypatch):
    fake = _fake_run(tmp_path)

    def run(cmd, **kw):
        p = fake(cmd, **kw)
        (tmp_path / "eye_main.png").unlink()
        return p

    monkeypatch.setattr(runner.subprocess, "run", run)
    with pytest.raises(BlenderError, match="eye_main.png"):
        run_blender(Path("b.exe"), tmp_path / "scene.json", tmp_path)


def test_古い結果を読まない(tmp_path, monkeypatch):
    # 前の回の render_result.json が残っていても、今回 Blender が書かなければ止める
    (tmp_path / "render_result.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(runner.subprocess, "run", _fake_run(tmp_path, code=0, result=False))
    with pytest.raises(BlenderError, match="render_result.json"):
        run_blender(Path("b.exe"), tmp_path / "scene.json", tmp_path)
