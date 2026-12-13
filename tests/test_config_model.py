"""条件ファイルの型と、壊れた入力のメッセージのテスト。"""

import textwrap

import pytest

from massing_render.config.load import ConfigError, load_config, parse_config


def _errors(data) -> str:
    with pytest.raises(ConfigError) as e:
        parse_config(data)
    return str(e.value)


def test_最小の条件ファイルを読める(base_config):
    cfg = parse_config(base_config)
    assert cfg.name == "test_site"
    assert cfg.building.height.value == 6.5
    assert cfg.building.floors.value == 1
    assert cfg.look == "normal"


def test_閉じた点の並びは最後の点を落とす(base_config):
    base_config["building"]["outline"]["value"] = [[8, 0], [32, 0], [32, 20], [8, 20], [8, 0]]
    cfg = parse_config(base_config)
    assert len(cfg.building.outline.value) == 4


def test_必要な項目がない(base_config):
    del base_config["building"]
    msg = _errors(base_config)
    assert "building" in msg
    assert "必要な項目がありません" in msg


def test_書き間違いの項目は止める(base_config):
    base_config["building"]["hieght"] = 7.0
    msg = _errors(base_config)
    assert "building.hieght" in msg
    assert "知らない項目" in msg


def test_数値でない値(base_config):
    base_config["building"]["height"] = "abc"
    msg = _errors(base_config)
    assert "building.height" in msg
    assert "数値" in msg


def test_建ぺい率を百分率で書いたら止める(base_config):
    base_config["law"]["coverage_max"]["value"] = 60
    msg = _errors(base_config)
    assert "law.coverage_max" in msg
    assert "0.6" in msg


def test_容積率を百分率で書いたら止める(base_config):
    base_config["law"]["floor_area_ratio_max"]["value"] = 200
    msg = _errors(base_config)
    assert "law.floor_area_ratio_max" in msg


def test_点が足りない外形(base_config):
    base_config["building"]["outline"]["value"] = [[0, 0], [1, 0]]
    msg = _errors(base_config)
    assert "building.outline" in msg
    assert "3点以上" in msg


def test_辺が交差する外形(base_config):
    # 8の字（蝶ネクタイ）の形
    base_config["building"]["outline"]["value"] = [[0, 0], [10, 10], [10, 0], [0, 10]]
    msg = _errors(base_config)
    assert "building.outline" in msg
    assert "交差" in msg


def test_BUG007回帰_外形に同じ点が続けば止める(base_config, tmp_path, monkeypatch):
    # 同じ点が続く（長さ 0 の辺）外形は check を通り、render で 0 で割って落ちた。
    # 黙って点を落とすと辺の番号（front_edge・road_edges）がずれるので、止めて直してもらう
    base_config["building"]["outline"]["value"] = [[12, 25], [48, 25], [48, 25], [48, 45], [12, 45]]
    msg = _errors(base_config)
    assert "building.outline" in msg
    assert "同じ点" in msg and "[48, 25]" in msg


def test_正面の辺の番号が外形にない(base_config):
    base_config["building"]["front_edge"] = 4  # 4辺なので 0〜3
    msg = _errors(base_config)
    assert "building.front_edge" in msg
    assert "0〜3" in msg


def test_道路に面した辺の番号が敷地にない(base_config):
    base_config["site"]["road_edges"] = [0, 7]
    msg = _errors(base_config)
    assert "site.road_edges" in msg


def test_外装の辺の番号と範囲(base_config):
    base_config["building"]["facades"] = [
        {"edge": 0, "along": [2, 30], "z": [0, 3], "kind": "glass"},  # 辺0 は 24m
        {"edge": 9, "along": [0, 1], "z": [0, 3], "kind": "panel"},
        {"edge": 0, "along": [0, 24], "z": [0, 3], "kind": "louver"},  # 辺にぴったりはよい
    ]
    msg = _errors(base_config)
    assert "building.facades[0].along" in msg
    assert "24" in msg
    assert "building.facades[1].edge" in msg
    assert "facades[2]" not in msg


def test_外装の範囲の始まりと終わりが逆(base_config):
    # 項目ごとの型のエラーがあるときは、項目をまたぐ検査（辺の長さ）はまだ走らない
    base_config["building"]["facades"] = [
        {"edge": 1, "along": [3, 1], "z": [0, 3], "kind": "louver"},
    ]
    assert "building.facades[0].along" in _errors(base_config)


def test_方立で割る枚数はガラスだけ(base_config):
    base_config["building"]["facades"] = [
        {"edge": 0, "along": [0, 4], "z": [0, 3], "kind": "panel", "panes": 3}
    ]
    assert "panes" in _errors(base_config)


def test_立体は外形か縮める距離のどちらか一方(base_config):
    base_config["volumes"] = [
        {"name": "a", "bottom": 0, "top": 3},
        {"name": "b", "bottom": 0, "top": 3, "inset": 1, "outline": [[0, 0], [1, 0], [1, 1]]},
    ]
    msg = _errors(base_config)
    assert "volumes[0]" in msg
    assert "volumes[1]" in msg


def test_立体の下端と上端が逆(base_config):
    base_config["volumes"] = [
        {"name": "tower", "outline": [[10, 5], [14, 5], [14, 9], [10, 9]], "bottom": 9, "top": 6.5}
    ]
    msg = _errors(base_config)
    assert "volumes[0]" in msg
    assert "下端" in msg


def test_庇は既定で建築面積に入れない(base_config):
    base_config["volumes"] = [
        {
            "name": "canopy",
            "kind": "canopy",
            "outline": [[8, -2], [32, -2], [32, 0], [8, 0]],
            "bottom": 3,
            "top": 3.3,
        },
        {"name": "tower", "outline": [[10, 5], [14, 5], [14, 9], [10, 9]], "bottom": 6.5, "top": 9},
        {
            "name": "canopy2",
            "kind": "canopy",
            "outline": [[8, 20], [32, 20], [32, 21], [8, 21]],
            "bottom": 3,
            "top": 3.3,
            "in_building_area": True,
        },
    ]
    cfg = parse_config(base_config)
    assert [v.counts_in_building_area for v in cfg.volumes] == [False, True, True]


def test_屋根はある部品の上にしか置けない(base_config):
    base_config["roofs"] = [{"name": "roof_a", "on": "nothing", "parapet_top": 7.0}]
    msg = _errors(base_config)
    assert "roofs[0].on" in msg
    assert "nothing" in msg


def test_屋根の勾配の辺の番号(base_config):
    base_config["roofs"] = [
        {
            "name": "roof_a",
            "on": "body",
            "parapet_top": 7.0,
            "slope": {"edge": 5, "start": 5.5, "end": 6.5},
        }
    ]
    assert "roofs[0].slope.edge" in _errors(base_config)


def test_知らない材料を指したら止める(base_config):
    base_config["building"]["material"] = "red_brick"
    msg = _errors(base_config)
    assert "building.material" in msg
    assert "red_brick" in msg


def test_材料の色(base_config):
    base_config["materials"] = {"wall": {"color": "#zzzzzz"}}
    assert "materials.wall.color" in _errors(base_config)


def test_自由のカメラは位置と注視点が要る(base_config):
    base_config["cameras"] = [{"name": "free1", "kind": "free"}]
    assert "cameras[0]" in _errors(base_config)


def test_カメラの横縦の比は1から3(base_config):
    base_config["cameras"] = [{"name": "eye", "kind": "eye", "aspect": 3.5}]
    assert "cameras[0].aspect" in _errors(base_config)


def test_エラーはまとめて出す(base_config):
    base_config["building"]["height"] = "abc"
    base_config["law"]["coverage_max"]["value"] = 60
    msg = _errors(base_config)
    assert "building.height" in msg
    assert "law.coverage_max" in msg


# --- ファイルから読む ---------------------------------------------------------


def _write(tmp_path, text, name="site.yaml"):
    p = tmp_path / name
    p.write_text(textwrap.dedent(text), encoding="utf-8")
    return p


def test_ファイルがない(tmp_path):
    with pytest.raises(ConfigError, match="見つかりません"):
        load_config(tmp_path / "none.yaml")


def test_YAMLの書き方の間違いは行番号を出す(tmp_path):
    p = _write(tmp_path, "name: a\nsite: [1, 2\n")
    with pytest.raises(ConfigError, match="行"):
        load_config(p)


def test_同じキーが2回あれば止める(tmp_path):
    # PyYAML はそのままだと後の値で黙って上書きする
    p = _write(
        tmp_path,
        """\
        name: a
        building:
          height: 6.5
          height: 7.0
        """,
    )
    with pytest.raises(ConfigError, match=r"height.*2回|2回.*height"):
        load_config(p)


def test_on_や_no_を真偽値に読み替えない(tmp_path, base_config):
    # YAML 1.1 では on / no / yes が真偽値になる。屋根の on: を壊さないこと
    import yaml

    base_config["roofs"] = [{"name": "roof_a", "on": "body", "parapet_top": 7.0}]
    p = tmp_path / "site.yaml"
    p.write_text(yaml.safe_dump(base_config, allow_unicode=True), encoding="utf-8")
    cfg = load_config(p).config
    assert cfg.roofs[0].on == "body"


def test_型のエラーに行番号を付ける(tmp_path, base_config):
    import yaml

    base_config["building"]["height"] = "abc"
    p = tmp_path / "site.yaml"
    p.write_text(yaml.safe_dump(base_config, allow_unicode=True, sort_keys=False), encoding="utf-8")
    line = next(
        i + 1 for i, s in enumerate(p.read_text(encoding="utf-8").splitlines()) if "abc" in s
    )
    with pytest.raises(ConfigError) as e:
        load_config(p)
    assert f"{line}行" in str(e.value)


def test_資料一覧を読む(tmp_path, base_config):
    import yaml

    (tmp_path / "documents.yaml").write_text(
        textwrap.dedent(
            """\
            documents:
              - {id: A-01, title: 配置図, kind: drawing, use: shape, read: true}
              - {id: P-01, title: 竣工写真, kind: photo, use: reference, read: false}
            """
        ),
        encoding="utf-8",
    )
    base_config["documents"] = "documents.yaml"
    p = tmp_path / "site.yaml"
    p.write_text(yaml.safe_dump(base_config, allow_unicode=True), encoding="utf-8")
    loaded = load_config(p)
    assert loaded.documents is not None
    assert loaded.documents.get("A-01").read is True
    assert loaded.documents.get("a-01") is not None  # id は大文字小文字をそろえて引く
    assert loaded.documents.get("Z-99") is None
    assert loaded.documents_path == tmp_path / "documents.yaml"


def test_資料一覧のidが重なれば止める(tmp_path, base_config):
    import yaml

    (tmp_path / "documents.yaml").write_text(
        "documents:\n"
        "  - {id: A-01, kind: drawing, use: shape, read: true}\n"
        "  - {id: a-01, kind: drawing, use: shape, read: true}\n",
        encoding="utf-8",
    )
    base_config["documents"] = "documents.yaml"
    p = tmp_path / "site.yaml"
    p.write_text(yaml.safe_dump(base_config, allow_unicode=True), encoding="utf-8")
    with pytest.raises(ConfigError, match="A-01"):
        load_config(p)


def test_資料一覧のファイルがない(tmp_path, base_config):
    import yaml

    base_config["documents"] = "documents.yaml"
    p = tmp_path / "site.yaml"
    p.write_text(yaml.safe_dump(base_config, allow_unicode=True), encoding="utf-8")
    with pytest.raises(ConfigError, match="資料一覧"):
        load_config(p)
