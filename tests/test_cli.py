"""check コマンドのテスト。"""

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
