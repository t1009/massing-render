"""色分けの絵から、建物の範囲と名前つきパースを作るテスト（Blender なし。色分けの絵は手で作る）。"""

from PIL import Image

from massing_render.render.ids import IdTable, id_rgb
from massing_render.render.named import (
    OUTLINE_COLOR,
    decode_ids,
    invalid_ratio,
    label_points,
    make_work_images,
    mask_image,
    named_image,
)

W, H = 200, 120

TABLE = IdTable(
    parts=["body", "sign0", "east_shop", "site"],
    categories={"body": "building", "sign0": "sign", "east_shop": "surrounding", "site": "site"},
)


def _ids(noise=0):
    """body: (20,20)-(120,100)、看板 sign0: (40,30)-(80,45)、周りの east_shop: (140,40)-(190,100)、
    敷地 site: 下の帯 y>=100。"""
    img = Image.new("RGB", (W, H), (0, 0, 0))

    def fill(box, i):
        r, g, b = id_rgb(i)
        img.paste((min(255, r + noise), max(0, g - noise), b), box)

    fill((0, 100, W, H), 4)
    fill((20, 20, 120, 100), 1)
    fill((40, 30, 80, 45), 2)
    fill((140, 40, 190, 100), 3)
    return img


def test_色分けの絵を番号に戻す():
    idx = decode_ids(_ids())
    assert idx.getpixel((60, 70)) == 1
    assert idx.getpixel((60, 35)) == 2
    assert idx.getpixel((160, 70)) == 3
    assert idx.getpixel((10, 110)) == 4
    assert idx.getpixel((5, 5)) == 0
    assert invalid_ratio(idx) == 0


def test_少しずれた色も戻す():
    # JPEG や丸めで数段ずれても戻る
    idx = decode_ids(_ids(noise=6))
    assert idx.getpixel((60, 70)) == 1
    assert invalid_ratio(idx) == 0


def test_にじんだ色は戻さない():
    img = _ids()
    img.paste((0, 0, 25), (0, 0, W, 10))  # 段のあいだ
    idx = decode_ids(img)
    assert idx.getpixel((5, 5)) == 255
    assert invalid_ratio(idx) == W * 10 / (W * H)


def test_建物の範囲():
    m = mask_image(decode_ids(_ids()), TABLE)
    assert m.getpixel((60, 70)) == 255  # 建物
    assert m.getpixel((60, 35)) == 255  # 看板も建物の範囲
    assert m.getpixel((160, 70)) == 0  # 周りの建物は入れない
    assert m.getpixel((10, 110)) == 0  # 敷地
    assert m.getpixel((5, 5)) == 0


def test_名前を書く場所は部品の内側の真ん中あたり():
    labels = {lb.part: lb for lb in label_points(decode_ids(_ids()), TABLE)}
    # 名前を書くのは建物・外装・屋根・看板・周りの建物だけ（敷地は書かない）
    assert set(labels) == {"body", "sign0", "east_shop"}
    e = labels["east_shop"]
    assert 150 <= e.x <= 180 and 55 <= e.y <= 85
    b = labels["body"]
    # body の中で、看板から離れた所
    assert 20 <= b.x < 120 and 45 <= b.y < 100
    assert labels["sign0"].area == 40 * 15


def test_小さすぎる部品には名前を書かない():
    img = _ids()
    t = IdTable(
        parts=["body", "sign0", "east_shop", "site", "tiny"],
        categories={**TABLE.categories, "tiny": "building"},
    )
    img.paste(id_rgb(5), (100, 80, 102, 82))  # 2x2 の部品
    labels = {lb.part for lb in label_points(decode_ids(img), t)}
    assert "tiny" not in labels


def test_名前つきパースは縁取りと名前を書く():
    main = Image.new("RGB", (W, H), (128, 128, 128))
    out = named_image(main, decode_ids(_ids()), TABLE)
    assert out.size == (W, H)
    # body の左の縁に縁取り
    assert out.getpixel((20, 70)) == OUTLINE_COLOR
    # 敷地と背景の境（名前を書かない部品どうし）には縁取りを付けない
    assert out.getpixel((5, 100)) == (128, 128, 128)
    # 元の絵は書き換えない
    assert main.getpixel((20, 70)) == (128, 128, 128)
    # 名前の所は元の灰色から変わっている（白い札）
    changed = sum(
        1
        for x in range(140, 190)
        for y in range(40, 100)
        if out.getpixel((x, y)) != (128, 128, 128)
    )
    assert changed > 100


def test_作業用の画像を書く(tmp_path):
    Image.new("RGB", (W, H), (128, 128, 128)).save(tmp_path / "eye.png")
    _ids().save(tmp_path / "eye_ids.png")
    files, notes = make_work_images(tmp_path, "eye", TABLE)
    assert [p.name for p in files] == ["eye_ids.png", "eye_mask.png", "eye_named.png"]
    assert notes == []
    with Image.open(tmp_path / "eye_named.png") as img:
        assert img.size == (W, H)


def test_色が戻らなければ名前つきを作らず注意(tmp_path):
    Image.new("RGB", (W, H), (128, 128, 128)).save(tmp_path / "eye.png")
    img = _ids()
    img.paste((0, 0, 25), (0, 0, W, 30))  # 25% がにじんだ色
    img.save(tmp_path / "eye_ids.png")
    files, notes = make_work_images(tmp_path, "eye", TABLE)
    assert files == []
    assert not (tmp_path / "eye_named.png").exists()
    # 色の戻らない色分けは、後で checkback が取り違えないよう残さない
    assert not (tmp_path / "eye_ids.png").exists()
    assert any("色が戻りません" in n for n in notes)


def test_色分けの絵がなければ注意(tmp_path):
    Image.new("RGB", (W, H)).save(tmp_path / "eye.png")
    files, notes = make_work_images(tmp_path, "eye", TABLE)
    assert files == [] and any("eye_ids.png" in n for n in notes)


def test_ルーバーのような縞の部品は外側だけ縁取る():
    # 羽と隙間（後ろの body）が交互に並ぶと、羽ごとに縁取りが付いて塗りつぶしたように見えた
    img = _ids()
    for x in range(140, 190, 4):  # 2 画素の羽と 2 画素の隙間
        img.paste(id_rgb(3), (x, 40, x + 2, 100))
        img.paste(id_rgb(1), (x + 2, 40, x + 4, 100))
    main = Image.new("RGB", (W, H), (128, 128, 128))
    out = named_image(main, decode_ids(img), TABLE)
    inside = [out.getpixel((x, 70)) for x in range(146, 184)]
    # 内側（名前の札のあたりを除く）に縁取りの色がほとんど出ない
    assert sum(1 for c in inside if c == OUTLINE_COLOR) <= 4
    assert out.getpixel((140, 50)) == OUTLINE_COLOR  # 外側は縁取る
