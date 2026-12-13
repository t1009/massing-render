"""素材（Poly Haven）の取り置きと、空の画像（.hdr）の読み取りのテスト。通信はしない（取りに行く関数を差し替える）。"""

import hashlib
import json
import math

import pytest

from massing_render.assets.catalog import SKY, TEXTURES
from massing_render.assets.hdr import find_sun, write_hdr
from massing_render.assets.polyhaven import ensure_assets

# --- .hdr ---------------------------------------------------------------------


def _spot(w, h, sx, sy):
    def px(x, y):
        return (50.0, 45.0, 40.0) if (x, y) == (sx, sy) else (0.5, 0.6, 0.9)

    return px


@pytest.mark.parametrize("rle", [True, False])
def test_いちばん明るい画素を太陽とみなす(tmp_path, rle):
    # 幅 64、高さ 32。太陽は x=16（u = 16.5/64）、y=8（上から 1/4 → 高さ 45° 付近）
    p = tmp_path / "sky.hdr"
    write_hdr(p, 64, 32, _spot(64, 32, 16, 8), rle=rle)
    sun = find_sun(p)
    assert sun.u == pytest.approx(16.5 / 64)
    # 高さ = (0.5 - 8.5/32) * 180°
    assert sun.elevation_deg == pytest.approx((0.5 - 8.5 / 32) * 180)


def test_hdrでないファイルはエラー(tmp_path):
    p = tmp_path / "x.hdr"
    p.write_bytes(b"not an hdr")
    with pytest.raises(ValueError, match="hdr"):
        find_sun(p)


# --- 取り置き -----------------------------------------------------------------


class FakeHaven:
    """Poly Haven の API の代わり。呼ばれた URL を数える。"""

    def __init__(self, tmp_path, fail=False):
        self.calls = []
        self.fail = fail
        sky = tmp_path / "src_sky.hdr"
        write_hdr(sky, 32, 16, _spot(32, 16, 8, 4))
        self.sky_bytes = sky.read_bytes()

    def __call__(self, url):
        self.calls.append(url)
        if self.fail:
            raise OSError("通信できません")
        if "/info/" in url:
            return json.dumps({"name": "X", "authors": {"Someone": "All"}}).encode()
        if "/files/" in url:
            aid = url.rsplit("/", 1)[1]
            if aid == SKY.asset_id:
                return json.dumps(
                    {
                        "hdri": {
                            "2k": {
                                "hdr": {
                                    "url": f"https://dl/{aid}.hdr",
                                    "md5": hashlib.md5(self.sky_bytes).hexdigest(),
                                }
                            }
                        }
                    }
                ).encode()
            body = b"jpgdata"
            md5 = hashlib.md5(body).hexdigest()
            return json.dumps(
                {
                    "Diffuse": {"1k": {"jpg": {"url": f"https://dl/{aid}_diff.jpg", "md5": md5}}},
                    "Displacement": {
                        "1k": {"jpg": {"url": f"https://dl/{aid}_disp.jpg", "md5": md5}}
                    },
                }
            ).encode()
        if url.endswith(".hdr"):
            return self.sky_bytes
        return b"jpgdata"


def test_初回は取りに行き_2回目は取り置きを使う(tmp_path):
    fake = FakeHaven(tmp_path)
    cache = tmp_path / "assets"
    a = ensure_assets({"plaster"}, True, cache, offline=False, fetch=fake)
    assert a.textures["plaster"].color.is_file()
    assert a.textures["plaster"].height.is_file()
    assert a.textures["plaster"].size_m == TEXTURES["plaster"].size_m
    assert a.sky is not None and a.sky.path.is_file()
    assert a.sky.sun.u == pytest.approx(8.5 / 32)
    n = len(fake.calls)
    assert n > 0

    b = ensure_assets({"plaster"}, True, cache, offline=False, fetch=fake)
    assert len(fake.calls) == n  # 2回目は通信しない
    assert b.textures["plaster"].color == a.textures["plaster"].color


def test_使った素材と作者を出す(tmp_path):
    a = ensure_assets(
        {"plaster", "asphalt"}, True, tmp_path / "assets", offline=False, fetch=FakeHaven(tmp_path)
    )
    ids = {c.asset_id for c in a.credits}
    assert ids == {TEXTURES["plaster"].asset_id, TEXTURES["asphalt"].asset_id, SKY.asset_id}
    c = a.credits[0]
    assert c.authors == ("Someone",)
    assert c.license == "CC0"
    assert c.url.startswith("https://polyhaven.com/a/")


def test_通信しない指定で取り置きがなければ色だけにして注意(tmp_path):
    fake = FakeHaven(tmp_path)
    a = ensure_assets({"plaster"}, True, tmp_path / "assets", offline=True, fetch=fake)
    assert fake.calls == []
    assert a.textures == {} and a.sky is None
    assert any("plaster" in n for n in a.notes)


def test_通信できなければ色だけにして注意(tmp_path):
    a = ensure_assets(
        {"plaster"}, False, tmp_path / "assets", offline=False, fetch=FakeHaven(tmp_path, fail=True)
    )
    assert a.textures == {}
    assert any("通信" in n for n in a.notes)


def test_md5が合わなければ使わない(tmp_path):
    fake = FakeHaven(tmp_path)
    orig = fake.__call__

    def broken(url):
        data = orig(url)
        return b"broken" if url.endswith("_diff.jpg") else data

    a = ensure_assets({"plaster"}, False, tmp_path / "assets", offline=False, fetch=broken)
    assert a.textures == {}
    assert any("md5" in n for n in a.notes)
    # 壊れたファイルを取り置きに残さない
    assert not list((tmp_path / "assets").rglob("*_diff.jpg"))


def test_素材の一覧は実物の大きさを持つ():
    for t in TEXTURES.values():
        assert t.size_m and t.size_m > 0
    assert SKY.kind == "hdri"
    # 建物に使う素材に、継ぎ目・縞の入るもの（板・タイル・れんが）を入れない
    assert not any(w in t.asset_id for t in TEXTURES.values() for w in ("plank", "brick", "tile"))


def test_方位の角度の取り方():
    # u=0.5 が +X、u が増えると時計回り（上から見て）
    from massing_render.assets.hdr import u_to_angle

    assert u_to_angle(0.5) == pytest.approx(0)
    assert u_to_angle(0.25) == pytest.approx(math.pi / 2)  # +Y
    assert u_to_angle(0.75) == pytest.approx(-math.pi / 2)  # -Y


def test_空の明るさの中央値(tmp_path):
    p = tmp_path / "sky.hdr"
    write_hdr(p, 64, 32, _spot(64, 32, 16, 8))
    # 空の画素は (0.5, 0.6, 0.9)。RGBE の丸めで少しずれる
    assert find_sun(p).sky_median == pytest.approx(0.9, rel=0.01)
