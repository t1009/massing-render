"""intake（資料一覧）のテスト。spec「intake」の決まりを、架空の資料フォルダを作って確かめる。"""

import json

import numpy as np
import pytest
import yaml

from massing_render.config.load import load_config, load_documents
from massing_render.imaging import write_rgb
from massing_render.intake import IntakeError, guess_kind, intake


def _text_pdf(make_pdf, name, *texts, folder="docs/drawings", pages=1):
    def draw(c, i=0):
        for k, t in enumerate(texts):
            c.drawString(20, 180 - 10 * k, t)
        c.line(20, 50, 120, 50)

    return make_pdf(draw if pages == 1 else draw, name=name, folder=folder, pages=pages)


def _image(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    write_rgb(path, np.full((30, 40, 3), 200, np.uint8))
    return path


@pytest.fixture
def docs(tmp_path, make_pdf):
    """架空の物件の資料フォルダ。"""
    _text_pdf(make_pdf, "A-11_配置図.pdf", "配置図 S=1/200", "敷地面積 1,080.00m2")
    _text_pdf(make_pdf, "A-21.pdf", "南立面図 S=1/100", "最高高さ 23,500")
    _text_pdf(make_pdf, "A-31.pdf", "断面図 S=1/100", "部分詳細 S=1/50")
    _text_pdf(make_pdf, "R-11.pdf", "全部事項証明書（土地）", "地積 1078.52", folder="docs")
    _text_pdf(make_pdf, "B-11_建築計画概要.pdf", "建築計画概要", "建ぺい率 80%", folder="docs")
    d = tmp_path / "docs"
    (d / "M-11_打合せ記録.md").write_text(
        "# 打合せ記録\n\n夜のパースも見たい。\n", encoding="utf-8"
    )
    _image(d / "photo" / "P-01_竣工写真.jpg")
    _image(d / "既存パース_外注.png")
    _image(d / "map" / "MAP-11_地図.png")
    (d / "map" / "MAP-11_地図.json").write_text(
        json.dumps({"url": "https://maps.example/tile", "retrieved": "2026-12-01T10:00+09:00"}),
        encoding="utf-8",
    )
    _image(d / "map" / "地図の写し.png")  # 出典がない
    (d / ".DS_Store").write_bytes(b"x")
    (d / "~$打合せ.docx").write_bytes(b"x")
    return d


def _entries(out):
    data = yaml.safe_load((out / "documents.yaml").read_text(encoding="utf-8"))
    return {e["file"]: e for e in data["documents"]}, data


# --- 一覧 ----------------------------------------------------------------------------------


def test_資料フォルダを全部読み_ファイルごとに一覧にする(docs, tmp_path):
    out = tmp_path / "work" / "office"
    r = intake(docs, out, "office")
    e, data = _entries(out)
    assert set(e) == {
        "drawings/A-11_配置図.pdf",
        "drawings/A-21.pdf",
        "drawings/A-31.pdf",
        "R-11.pdf",
        "B-11_建築計画概要.pdf",
        "M-11_打合せ記録.md",
        "photo/P-01_竣工写真.jpg",
        "既存パース_外注.png",
        "map/MAP-11_地図.png",
        "map/地図の写し.png",
    }  # 隠しファイル・一時ファイル・地図の出典の JSON は資料にしない
    assert e["drawings/A-11_配置図.pdf"]["id"] == "A-11"
    assert e["drawings/A-11_配置図.pdf"]["title"] == "配置図 1/200"
    assert e["drawings/A-21.pdf"]["title"] == "南立面図 1/100"
    assert (e["drawings/A-21.pdf"]["kind"], e["drawings/A-21.pdf"]["use"]) == ("drawing", "shape")
    assert (e["R-11.pdf"]["kind"], e["R-11.pdf"]["use"]) == ("registry", "shape")
    assert (e["M-11_打合せ記録.md"]["kind"], e["M-11_打合せ記録.md"]["use"]) == (
        "minutes",
        "presentation",
    )
    # 読んだかどうかは人が決める。intake は読んでいないにする
    assert all(x["read"] is False for x in e.values())
    assert data["folder"] == str(docs.resolve())
    assert len(r.entries) == 10


def test_竣工写真と既存のパースは答え合わせ用で形を取らない(docs, tmp_path):
    out = tmp_path / "out"
    intake(docs, out, "office")
    e, _ = _entries(out)
    for f, kind in (("photo/P-01_竣工写真.jpg", "photo"), ("既存パース_外注.png", "perspective")):
        assert (e[f]["kind"], e[f]["use"]) == (kind, "reference")
        assert "形は取らない" in e[f]["note"]


def test_出典のない地図は根拠に書けないと注意する(docs, tmp_path):
    out = tmp_path / "out"
    r = intake(docs, out, "office")
    e, _ = _entries(out)
    assert e["map/MAP-11_地図.png"]["kind"] == "map"
    assert "https://maps.example/tile" in e["map/MAP-11_地図.png"]["note"]
    assert "出典" in e["map/地図の写し.png"]["note"]
    assert any("地図の写し.png" in m and "出典" in m for m in r.messages)


def test_BUG015回帰_PDFの地図の出典のJSONを資料にしない(tmp_path, make_pdf):
    _text_pdf(make_pdf, "MAP-12_地図.pdf", "地理院地図", folder="docs/map")
    d = tmp_path / "docs"
    (d / "map" / "MAP-12_地図.json").write_text(
        json.dumps({"url": "https://maps.example/print", "retrieved": "2026-12-01T10:00+09:00"}),
        encoding="utf-8",
    )
    (d / "集計.json").write_text("{}", encoding="utf-8")  # 地図の出典でない JSON は資料
    out = tmp_path / "out"
    intake(d, out, "office")
    e, _ = _entries(out)
    assert set(e) == {"map/MAP-12_地図.pdf", "集計.json"}
    assert e["map/MAP-12_地図.pdf"]["kind"] == "map"
    assert "https://maps.example/print" in e["map/MAP-12_地図.pdf"]["note"]


def test_idはファイル名から取り_なければ種類から振り_重ならない(tmp_path, make_pdf):
    _text_pdf(make_pdf, "A-11.pdf", "配置図", folder="d")
    _text_pdf(make_pdf, "A-11_rev.pdf", "配置図", folder="d")
    _text_pdf(make_pdf, "南立面図.pdf", "立面図", folder="d")
    out = tmp_path / "out"
    intake(tmp_path / "d", out, "x")
    e, _ = _entries(out)
    assert e["A-11.pdf"]["id"] == "A-11"
    assert e["A-11_rev.pdf"]["id"] == "A-11-2"
    assert e["南立面図.pdf"]["id"] == "D-1"
    load_documents(out / "documents.yaml")  # 型の検査を通る（id が重ならない）


@pytest.mark.parametrize(
    ("name", "text", "kind"),
    [
        ("A-01.pdf", "1階平面図 S=1/100", "drawing"),
        ("R-01.pdf", "全部事項証明書 地積", "registry"),
        ("doc.pdf", "打合せ記録 2026-12-02", "minutes"),
        ("竣工写真.jpg", "", "photo"),
        ("img_001.jpg", "", "photo"),
        ("外観パース.jpg", "", "perspective"),
        ("地理院地図.png", "", "map"),
        ("B-01.pdf", "建築計画概要", "other"),
        # 図面の注記に「登記」とあっても図面
        ("A-02.pdf", "配置図 S=1/200 敷地面積は登記による", "drawing"),
    ],
)
def test_種類の見分け(name, text, kind):
    assert guess_kind(name, text) == kind


# --- ページの画像と文字 ------------------------------------------------------------------------


def test_PDFはページごとの画像と文字の一覧を作る(tmp_path, make_pdf):
    _text_pdf(make_pdf, "A-21.pdf", "南立面図 S=1/100", folder="d", pages=2)
    out = tmp_path / "out"
    r = intake(tmp_path / "d", out, "x")
    assert (out / "intake" / "pages" / "A-21_p1.png").is_file()
    assert (out / "intake" / "pages" / "A-21_p2.png").is_file()
    text = (out / "intake" / "text" / "A-21.md").read_text(encoding="utf-8")
    assert "南立面図" in text and "1/100" in text
    assert r.entries[0].pages == 2


def test_1ページに縮尺が2つある図面は注意する(docs, tmp_path):
    r = intake(docs, tmp_path / "out", "office")
    assert any("A-31" in m and "縮尺が2つ以上" in m for m in r.messages)


# --- 突き合わせ ------------------------------------------------------------------------------


def test_2つ以上の資料にある値の突き合わせの候補を出す(docs, tmp_path):
    out = tmp_path / "out"
    intake(docs, out, "office")
    report = (out / "intake" / "report.md").read_text(encoding="utf-8")
    assert "| 高さ | A-21・A-31 |" in report  # 立面図と断面図
    assert "| 敷地 | A-11・B-11・R-11 |" in report  # 配置図・建築概要・登記


# --- 条件ファイルのひな形 ------------------------------------------------------------------------


def test_条件ファイルのひな形を作り_根拠に資料のidを入れる(docs, tmp_path):
    out = tmp_path / "out"
    intake(docs, out, "office")
    data = yaml.safe_load((out / "site.yaml").read_text(encoding="utf-8"))
    assert data["name"] == "office"
    assert data["documents"] == "documents.yaml"
    assert data["site"]["outline"]["source"].startswith("A-11")
    assert data["site"]["registered_area"]["source"].startswith("R-11")
    assert data["building"]["height"]["source"].startswith("A-21")
    assert data["building"]["height"]["cross"]["source"].startswith("A-31")
    # 値は推測しない（資料を読んで人が書く）
    assert data["building"]["height"]["value"] is None


# --- 一覧が正本 -------------------------------------------------------------------------------


def test_一覧は正本_読み直しても人の書き換えとコメントを残し_新しい資料だけ足す(
    docs, tmp_path, make_pdf
):
    out = tmp_path / "out"
    intake(docs, out, "office")
    path = out / "documents.yaml"
    text = path.read_text(encoding="utf-8")
    line = next(ln for ln in text.splitlines() if "drawings/A-11_配置図.pdf" in ln)
    edited = line.replace("read: false", "read: true").replace(
        "title: 配置図 1/200", "title: 配置図（確定版）"
    )
    text = text.replace(line, "  # A-11 は 12/3 に読んだ\n" + edited)
    path.write_text(text, encoding="utf-8")
    (docs / "M-11_打合せ記録.md").unlink()
    _text_pdf(make_pdf, "A-22.pdf", "東立面図 S=1/100")

    r = intake(docs, out, "office")
    after = path.read_text(encoding="utf-8")
    assert "# A-11 は 12/3 に読んだ" in after
    e, _ = _entries(out)
    assert e["drawings/A-11_配置図.pdf"]["read"] is True
    assert e["drawings/A-11_配置図.pdf"]["title"] == "配置図（確定版）"
    assert e["drawings/A-22.pdf"]["read"] is False
    # 消えた資料は一覧から消さず、知らせる（消すかは人が決める）
    assert "M-11_打合せ記録.md" in e
    assert any("M-11" in m and "ありません" in m for m in r.messages)
    load_documents(path)


def test_条件ファイルのひな形は上書きしない(docs, tmp_path):
    out = tmp_path / "out"
    intake(docs, out, "office")
    (out / "site.yaml").write_text("name: office  # 人が書いた\n", encoding="utf-8")
    r = intake(docs, out, "office")
    assert (out / "site.yaml").read_text(encoding="utf-8") == "name: office  # 人が書いた\n"
    assert (out / "intake" / "site_template.yaml").is_file()
    assert any("site_template.yaml" in m for m in r.messages)


# --- 出力先 --------------------------------------------------------------------------------------


def test_資料フォルダには書かない(docs):
    with pytest.raises(IntakeError, match="資料フォルダ"):
        intake(docs, docs / "out", "office")


def test_資料フォルダがなければ止める(tmp_path):
    with pytest.raises(IntakeError, match="ありません"):
        intake(tmp_path / "nothing", tmp_path / "out", "office")


def test_一覧が資料フォルダを指せば_書き出しはその資料フォルダを止める(
    tmp_path, base_config, make_pdf
):
    """一覧（documents.yaml）が作業フォルダにあっても、書いてはいけないのは一覧の folder の資料フォルダ。"""
    from massing_render.cli import main

    docs = tmp_path / "docs"
    _text_pdf(make_pdf, "A-01.pdf", "配置図 S=1/200", folder="docs")
    work = tmp_path / "work" / "test_site"
    work.mkdir(parents=True)
    (work / "documents.yaml").write_text(
        yaml.safe_dump(
            {
                "folder": str(docs),
                "documents": [
                    {"id": i, "kind": "drawing", "use": "shape", "read": True}
                    for i in ("A-01", "A-02", "A-05", "R-01", "B-01")
                ],
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    base_config["documents"] = "documents.yaml"
    cfg = work / "site.yaml"
    cfg.write_text(yaml.safe_dump(base_config, allow_unicode=True), encoding="utf-8")
    assert load_config(cfg).documents_folder == docs.resolve()
    assert main(["check", str(cfg), "--out", str(work)]) == 0  # 一覧の隣（作業フォルダ）には書ける
    assert main(["check", str(cfg), "--out", str(docs / "out")]) == 2


# --- コマンド -------------------------------------------------------------------------------------


def test_コマンド_一覧とひな形を作る(docs, tmp_path, capsys, monkeypatch):
    from massing_render.cli import main
    from massing_render.workdir import ENV_WORKDIR

    monkeypatch.setenv(ENV_WORKDIR, str(tmp_path / "work"))
    assert main(["intake", str(docs), "--name", "office"]) == 0
    assert (tmp_path / "work" / "office" / "documents.yaml").is_file()
    out = capsys.readouterr().out
    assert "資料 10 件" in out


def test_コマンド_名前がフォルダ名から決まらなければ指定を求める(docs, tmp_path, capsys):
    from massing_render.cli import main

    jp = tmp_path / "資料"
    docs.rename(jp)
    assert main(["intake", str(jp), "--out", str(tmp_path / "o")]) == 2
    assert "--name" in capsys.readouterr().err


def test_BUG016回帰_数字だけの名前でもひな形の名前は文字のまま(docs, tmp_path, monkeypatch):
    """資料フォルダの名前が「2026」なら、ひな形の name: 2026 は YAML で数になり、check で止まっていた。"""
    from massing_render.cli import main
    from massing_render.workdir import ENV_WORKDIR

    monkeypatch.setenv(ENV_WORKDIR, str(tmp_path / "work"))
    year = tmp_path / "2026"
    docs.rename(year)
    assert main(["intake", str(year)]) == 0
    data = yaml.safe_load((tmp_path / "work" / "2026" / "site.yaml").read_text(encoding="utf-8"))
    assert data["name"] == "2026"


@pytest.mark.parametrize("name", ["_office", "-office"])
def test_BUG016回帰_コマンドの名前の決まりは条件ファイルと同じ(docs, tmp_path, capsys, name):
    """条件ファイルの name は英数字で始まる。intake がそれより緩いと、作ったひな形を check で止める。"""
    from massing_render.cli import main

    assert main(["intake", str(docs), f"--name={name}", "--out", str(tmp_path / "o")]) == 2
    assert "--name" in capsys.readouterr().err
    assert not (tmp_path / "o").exists()
