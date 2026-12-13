"""check・render コマンドのテスト。"""

import pytest
import yaml

from massing_render.cli import main
from massing_render.workdir import ENV_WORKDIR


def _write(tmp_path, cfg):
    p = tmp_path / "site.yaml"
    p.write_text(yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return p


def test_NGがなければ0で終わりレポートを書く(tmp_path, monkeypatch, base_config, capsys):
    monkeypatch.setenv(ENV_WORKDIR, str(tmp_path / "work"))
    code = main(["check", str(_write(tmp_path, base_config))])
    assert code == 0
    report = tmp_path / "work" / "test_site" / "report.md"
    assert report.is_file()
    assert "# check レポート: test_site" in report.read_text(encoding="utf-8")
    out = capsys.readouterr().out
    assert "要確認" in out
    assert str(report) in out


def test_NGがあれば1で終わる(tmp_path, monkeypatch, base_config, capsys):
    monkeypatch.setenv(ENV_WORKDIR, str(tmp_path / "work"))
    base_config["building"]["height"]["value"] = 12.0  # 制限 10 m を超える
    code = main(["check", str(_write(tmp_path, base_config))])
    assert code == 1
    assert "NG" in capsys.readouterr().out
    # NG でもレポートは書く（直すために読むので）
    assert (tmp_path / "work" / "test_site" / "report.md").is_file()


def test_壊れた条件ファイルは2で終わり理由を出す(tmp_path, monkeypatch, base_config, capsys):
    monkeypatch.setenv(ENV_WORKDIR, str(tmp_path / "work"))
    base_config["building"]["height"] = "abc"
    code = main(["check", str(_write(tmp_path, base_config))])
    assert code == 2
    err = capsys.readouterr().err
    assert "building.height" in err and "数値" in err
    assert not (tmp_path / "work").exists()


def test_出力先を指定できる(tmp_path, base_config):
    out = tmp_path / "custom"
    assert main(["check", str(_write(tmp_path, base_config)), "--out", str(out)]) == 0
    assert (out / "report.md").is_file()


def test_資料フォルダに書こうとしたら2で終わる(tmp_path, base_config, capsys):
    docs = tmp_path / "materials"
    docs.mkdir()
    (docs / "documents.yaml").write_text(
        "documents:\n  - {id: A-01, kind: drawing, use: shape, read: true}\n", encoding="utf-8"
    )
    base_config["documents"] = "materials/documents.yaml"
    code = main(["check", str(_write(tmp_path, base_config)), "--out", str(docs / "out")])
    assert code == 2
    assert "資料フォルダ" in capsys.readouterr().err


# --- render -------------------------------------------------------------------


def test_render_scene_onlyでscene_jsonを書く(tmp_path, monkeypatch, base_config, capsys):
    import json

    monkeypatch.setenv(ENV_WORKDIR, str(tmp_path / "work"))
    base_config["cameras"] = [{"name": "eye", "kind": "eye"}]
    code = main(["render", str(_write(tmp_path, base_config)), "--scene-only"])
    assert code == 0
    out = tmp_path / "work" / "test_site"
    scene = json.loads((out / "scene.json").read_text(encoding="utf-8"))
    assert scene["name"] == "test_site"
    report = (out / "report.md").read_text(encoding="utf-8")
    assert report.startswith("# render レポート: test_site")
    assert "scene.json" in report
    assert "scene.json" in capsys.readouterr().out


def test_render_NGがあれば書き出さない(tmp_path, monkeypatch, base_config, capsys):
    monkeypatch.setenv(ENV_WORKDIR, str(tmp_path / "work"))
    base_config["building"]["height"]["value"] = 12.0  # 制限 10 m を超える
    code = main(["render", str(_write(tmp_path, base_config)), "--scene-only"])
    assert code == 1
    out = tmp_path / "work" / "test_site"
    assert not (out / "scene.json").exists()
    assert (out / "report.md").is_file()  # 直すためにレポートは書く
    assert "書き出しません" in capsys.readouterr().out


def test_render_強制の指定ならNGでも書き出し_レポートに残す(
    tmp_path, monkeypatch, base_config, capsys
):
    monkeypatch.setenv(ENV_WORKDIR, str(tmp_path / "work"))
    base_config["building"]["height"]["value"] = 12.0
    code = main(["render", str(_write(tmp_path, base_config)), "--scene-only", "--force"])
    assert code == 0
    out = tmp_path / "work" / "test_site"
    assert (out / "scene.json").is_file()
    assert "強制" in (out / "report.md").read_text(encoding="utf-8")
    assert "強制" in capsys.readouterr().out


def test_render_書き出しの注意をレポートに出す(tmp_path, monkeypatch, base_config):
    monkeypatch.setenv(ENV_WORKDIR, str(tmp_path / "work"))
    base_config["cameras"] = [{"name": "eye", "kind": "eye"}]  # 道路がない → 注意
    main(["render", str(_write(tmp_path, base_config)), "--scene-only"])
    report = (tmp_path / "work" / "test_site" / "report.md").read_text(encoding="utf-8")
    assert "## 書き出しの注意" in report
    assert "道路" in report


class _FakeBlender:
    """Blender の代わり。scene.json を受け取り、カメラごとの本番の絵と色分けの絵を書いたことにする。

    色分けは、絵の真ん中に番号 1 の部品（body）が写っている絵。
    """

    def __init__(self):
        self.scenes = []

    def __call__(self, blender, scene_path, out, **kw):
        import json

        from PIL import Image

        from massing_render.render.ids import id_rgb
        from massing_render.render.runner import RenderOutput

        scene = json.loads(scene_path.read_text(encoding="utf-8"))
        self.scenes.append(scene)
        images, ids = [], []
        for c in scene["cameras"]:
            w, h = 64, 40
            p = out / f"{c['name']}.png"
            Image.new("RGB", (w, h), (120, 130, 140)).save(p)
            images.append(p)
            img = Image.new("RGB", (w, h), (0, 0, 0))
            img.paste(id_rgb(1), (16, 10, 48, 30))
            q = out / f"{c['name']}_ids.png"
            img.save(q)
            ids.append(q)
        (out / "scene.blend").write_bytes(b"blend")
        (out / "blender.log").write_text("log", encoding="utf-8")
        return RenderOutput(
            images, out / "scene.blend", "OPTIX", "5.3.1", 3.0, out / "blender.log", ids
        )


def _blender(monkeypatch, tmp_path, found=True):
    from massing_render import cli

    fake = _FakeBlender()
    exe = tmp_path / "blender.exe"
    monkeypatch.setattr(cli, "find_blender", lambda: exe if found else None)
    monkeypatch.setattr(cli, "run_blender", fake)
    monkeypatch.setenv("MASSING_RENDER_ASSETS", str(tmp_path / "assets"))
    return fake


def test_render_Blenderで書き出す(tmp_path, monkeypatch, base_config, capsys):
    monkeypatch.setenv(ENV_WORKDIR, str(tmp_path / "work"))
    fake = _blender(monkeypatch, tmp_path)
    base_config["cameras"] = [{"name": "eye", "kind": "eye"}]
    code = main(["render", str(_write(tmp_path, base_config)), "--offline"])
    assert code == 0
    out = tmp_path / "work" / "test_site"
    assert (out / "eye.png").is_file()
    report = (out / "report.md").read_text(encoding="utf-8")
    for name in ("eye.png", "scene.blend", "scene.json", "blender.log"):
        assert name in report
    assert "OPTIX" in report and "5.3.1" in report
    # 通信しない指定で取り置きがないので、質感は色だけ（注意に出る）
    assert all(m["texture_files"] is None for m in fake.scenes[0]["materials"].values())
    assert "通信しない" in report
    assert "eye.png" in capsys.readouterr().out


def test_render_下見は小さく少なく(tmp_path, monkeypatch, base_config):
    from massing_render.cli import PREVIEW_SAMPLES, PREVIEW_WIDTH

    monkeypatch.setenv(ENV_WORKDIR, str(tmp_path / "work"))
    fake = _blender(monkeypatch, tmp_path)
    base_config["cameras"] = [{"name": "eye", "kind": "eye"}]
    main(["render", str(_write(tmp_path, base_config)), "--offline", "--preview"])
    scene = fake.scenes[0]
    assert scene["render"]["samples"] == PREVIEW_SAMPLES
    w, h = scene["cameras"][0]["resolution"]
    assert w == PREVIEW_WIDTH
    # 横縦の比は変えない
    assert w / h == pytest.approx(16 / 10, rel=0.01)


def test_render_Blenderがなければ2で終わり_scene_jsonは残す(
    tmp_path, monkeypatch, base_config, capsys
):
    monkeypatch.setenv(ENV_WORKDIR, str(tmp_path / "work"))
    _blender(monkeypatch, tmp_path, found=False)
    code = main(["render", str(_write(tmp_path, base_config)), "--offline"])
    assert code == 2
    err = capsys.readouterr().err
    assert "Blender" in err and "MASSING_RENDER_BLENDER" in err
    assert (tmp_path / "work" / "test_site" / "scene.json").is_file()


def test_render_Blenderが失敗したら2で終わりレポートに残す(
    tmp_path, monkeypatch, base_config, capsys
):
    from massing_render import cli
    from massing_render.render.runner import BlenderError

    monkeypatch.setenv(ENV_WORKDIR, str(tmp_path / "work"))
    _blender(monkeypatch, tmp_path)

    def fail(*a, **kw):
        raise BlenderError("Blender が失敗しました（テスト）")

    monkeypatch.setattr(cli, "run_blender", fail)
    code = main(["render", str(_write(tmp_path, base_config)), "--offline"])
    assert code == 2
    assert "失敗" in capsys.readouterr().err
    report = (tmp_path / "work" / "test_site" / "report.md").read_text(encoding="utf-8")
    assert "失敗" in report


def test_render_名前つきパースと建物の範囲を書き_記録を残す(tmp_path, monkeypatch, base_config):
    import json

    monkeypatch.setenv(ENV_WORKDIR, str(tmp_path / "work"))
    fake = _blender(monkeypatch, tmp_path)
    base_config["cameras"] = [{"name": "eye", "kind": "eye"}]
    assert main(["render", str(_write(tmp_path, base_config)), "--offline"]) == 0
    out = tmp_path / "work" / "test_site"
    for name in ("eye_named.png", "eye_mask.png", "eye_ids.png", "render_manifest.json"):
        assert (out / name).is_file(), name
    m = json.loads((out / "render_manifest.json").read_text(encoding="utf-8"))
    assert m["cameras"] == ["eye"]
    assert m["parts"] == fake.scenes[0]["ids"]["parts"]
    assert m["named"] == ["eye"]
    assert "eye_named.png" in (out / "report.md").read_text(encoding="utf-8")


def test_render_今回ないカメラの絵を書き出せた後に消す(tmp_path, monkeypatch, base_config):
    monkeypatch.setenv(ENV_WORKDIR, str(tmp_path / "work"))
    _blender(monkeypatch, tmp_path)
    base_config["cameras"] = [{"name": "eye", "kind": "eye"}, {"name": "old", "kind": "aerial"}]
    cfg = _write(tmp_path, base_config)
    assert main(["render", str(cfg), "--offline"]) == 0
    base_config["cameras"] = [{"name": "eye", "kind": "eye"}]
    cfg = _write(tmp_path, base_config)
    assert main(["render", str(cfg), "--offline"]) == 0
    out = tmp_path / "work" / "test_site"
    assert not any(p.name.startswith("old") for p in out.iterdir())
    assert "old.png" in (out / "report.md").read_text(encoding="utf-8")  # 消したものもレポートに


def test_render_Blenderが失敗したら記録を書かず_前の作業用の画像を戻す(
    tmp_path, monkeypatch, base_config
):
    from massing_render import cli
    from massing_render.render.runner import BlenderError

    monkeypatch.setenv(ENV_WORKDIR, str(tmp_path / "work"))
    _blender(monkeypatch, tmp_path)
    base_config["cameras"] = [{"name": "eye", "kind": "eye"}]
    cfg = _write(tmp_path, base_config)
    assert main(["render", str(cfg), "--offline"]) == 0
    out = tmp_path / "work" / "test_site"
    manifest = (out / "render_manifest.json").read_text(encoding="utf-8")
    named = (out / "eye_named.png").read_bytes()

    def fail(*a, **kw):
        raise BlenderError("Blender が失敗しました（テスト）")

    monkeypatch.setattr(cli, "run_blender", fail)
    assert main(["render", str(cfg), "--offline"]) == 2
    # 名前の一覧が同じで本番の絵も書き換わっていないので、前の名前つきを戻す
    assert (out / "eye_named.png").read_bytes() == named
    assert (out / "render_manifest.json").read_text(encoding="utf-8") == manifest
    assert not (out / "_work").exists()


def test_render_名前つきを作れなくても本番の絵とレポートは残す(
    tmp_path, monkeypatch, base_config, capsys
):
    from massing_render import cli

    monkeypatch.setenv(ENV_WORKDIR, str(tmp_path / "work"))
    _blender(monkeypatch, tmp_path)

    def broken(*a, **kw):
        raise OSError("名前つきの絵を書けません（テスト）")

    monkeypatch.setattr(cli, "make_work_images", broken)
    base_config["cameras"] = [{"name": "eye", "kind": "eye"}]
    assert main(["render", str(_write(tmp_path, base_config)), "--offline"]) == 0
    out = tmp_path / "work" / "test_site"
    assert (out / "eye.png").is_file()
    report = (out / "report.md").read_text(encoding="utf-8")
    assert "名前つきパースを作れませんでした" in report
    assert not (out / "eye_named.png").exists()
