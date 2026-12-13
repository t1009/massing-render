"""見本の資料（examples/white_office/documents）で intake と pdf が手計算どおりに動くことのテスト。

正解は examples/white_office/site.yaml の値を、図面の縮尺 1/200（1 m = 5 mm）で紙の mm に直したもの。
  A-11 配置図: 敷地の左下が紙の (70, 80) mm。敷地 36 x 30 m → 紙の 180 x 150 mm
  A-21 南立面図: GL が紙の y = 70 mm（図面の原点から 14.0 m）。
      RFL 19.5 m → y = 70 + 97.5 = 167.5 mm、パラペット天端 20.6 m → 173.0 mm、
      塔屋のパラペット天端（最高高さ）23.5 m → 187.5 mm
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from massing_render.intake import intake
from massing_render.pdf.read import read_pdf

OFFICE = Path(__file__).resolve().parents[1] / "examples" / "white_office"
DOCS = OFFICE / "documents"
DRAWINGS = DOCS / "drawings"


def _h_at(r, y):
    found = [ln for ln in r.lines if ln.orient == "h" and ln.pos == pytest.approx(y, abs=0.05)]
    assert found, f"y={y} mm の横の線がない"
    return max(found, key=lambda ln: ln.length)


def _v_at(r, x):
    found = [ln for ln in r.lines if ln.orient == "v" and ln.pos == pytest.approx(x, abs=0.05)]
    assert found, f"x={x} mm の縦の線がない"
    return max(found, key=lambda ln: ln.length)


def test_見本の図面はsite_yamlから作り直したものと同じ(tmp_path):
    subprocess.run(
        [sys.executable, str(OFFICE / "make_documents.py"), "--out", str(tmp_path)],
        check=True,
        capture_output=True,
    )
    made = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*") if p.is_file())
    assert made, "make_documents.py が何も作らなかった"
    for rel in made:
        # バイト列は reportlab の版で変わるので、読み取った中身（文字・線・四角形）で比べる
        assert _content(DOCS / rel) == _content(tmp_path / rel), (
            f"{rel} が古い。make_documents.py を動かし直す"
        )


def _content(path: Path):
    """資料の中身。PDF はページごとの文字と線の位置（0.01 pt に丸める）、ほかは文字。"""
    if path.suffix.lower() != ".pdf":
        return path.read_text(encoding="utf-8")
    import pdfplumber

    def r(v):
        return round(float(v), 2)

    with pdfplumber.open(path) as pdf:
        return [
            (
                r(page.width),
                r(page.height),
                [(c["text"], r(c["x0"]), r(c["top"])) for c in page.chars],
                sorted(
                    (r(e["x0"]), r(e["top"]), r(e["x1"]), r(e["bottom"]), str(e.get("dash")))
                    for e in page.edges
                ),
            )
            for page in pdf.pages
        ]


@pytest.mark.parametrize("script", ["make_documents.py", "make_annotated.py"])
def test_BUG006回帰_英語版のWindowsの文字コードでも見本のスクリプトが日本語を出せる(
    script, tmp_path
):
    # GitHub Actions の Windows（英語版）は、パイプへの出力が cp1252 で、日本語の print で落ちた
    env = {**os.environ, "PYTHONIOENCODING": "cp1252"}
    p = subprocess.run(
        [sys.executable, str(OFFICE / script), "--help"],
        env=env,
        capture_output=True,
    )
    assert p.returncode == 0, p.stderr.decode("utf-8", "replace")
    if script == "make_documents.py":
        p = subprocess.run(
            [sys.executable, str(OFFICE / script), "--out", str(tmp_path)],
            env=env,
            capture_output=True,
        )
        assert p.returncode == 0, p.stderr.decode("utf-8", "replace")


def test_配置図_敷地の辺を縮尺どおりメートルで読む(tmp_path):
    r = read_pdf(DRAWINGS / "A-11.pdf", out=tmp_path)
    assert r.scale == 200
    # 南の辺（y = 80）は道路の線とつながるので、北の辺（y = 80 + 150 = 230）で確かめる
    north = _h_at(r, 230)
    assert (north.start, north.end) == (pytest.approx(70, abs=0.05), pytest.approx(250, abs=0.05))
    assert north.length_m(r.scale) == pytest.approx(36.0, abs=0.01)
    west = _v_at(r, 70)
    assert west.length_m(r.scale) == pytest.approx(30.0, abs=0.01)
    assert any(ln.dashed for ln in r.lines), "庇の破線がない"


def test_回ったページの南立面図_GLからの高さを手計算どおり読む(tmp_path):
    # A-21 は縦の紙に /Rotate 90 で、表示は横長。範囲は建物と高さの記号のまわり
    r = read_pdf(DRAWINGS / "A-21.pdf", box=(60, 50, 300, 200), out=tmp_path)
    assert r.size == (pytest.approx(420, abs=0.1), pytest.approx(297, abs=0.1))
    assert r.scale == 200
    gl = _h_at(r, 70.0)
    assert gl.pos_m(r.scale) == pytest.approx(14.0)
    for y, height in ((167.5, 19.5), (173.0, 20.6), (187.5, 23.5)):
        ln = _h_at(r, y)
        assert ln.frame_of is None, f"{height} m の線を文字の枠と読んだ"
        assert ln.pos_m(r.scale) - gl.pos_m(r.scale) == pytest.approx(height, abs=0.001)
    # 高さの記号の枠は、それぞれの文字の枠として出す（隣の記号と取り違えない）
    for label in ("RFL", "パラペット天端", "最高高さ"):
        assert sum(ln.frame_of == label for ln in r.lines) == 4, label


def test_断面図_注記の別の縮尺があればメートルを出さない(tmp_path):
    r = read_pdf(DRAWINGS / "A-31.pdf", out=tmp_path)
    assert r.scale is None
    assert set(r.scales_found) == {200, 50}
    assert any("2つ以上" in m for m in r.messages)


def test_見本の資料フォルダを一覧にする(tmp_path):
    out = tmp_path / "white_office"
    r = intake(DOCS, out, "white_office")
    kinds = {e.id: e.kind for e in r.entries}
    assert kinds == {
        "A-11": "drawing",
        "A-21": "drawing",
        "A-22": "drawing",
        "A-31": "drawing",
        "B-11": "other",
        "R-11": "registry",
        "M-11": "minutes",
    }
    report = (out / "intake" / "report.md").read_text(encoding="utf-8")
    assert "A-21・A-22・A-31" in report  # 高さを突き合わせる資料
    assert any("A-31" in m and "縮尺" in m for m in r.messages)
