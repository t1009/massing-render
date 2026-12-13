"""使う素材の一覧（Poly Haven、CC0）。

- 質感の名前（条件ファイルの ``materials.<名前>.texture``）から Poly Haven の素材を引く
- ``size_m`` は素材の1枚が表す実物の大きさ [m]（Poly Haven の dimensions）。これで貼る大きさを決める
- 継ぎ目・縞・型枠の線が入った素材（板・タイル・れんが）は入れない。資料にない割付や階を描いたように見える
- 選んだ理由は docs/adr/0007
"""

from __future__ import annotations

from dataclasses import dataclass

LICENSE = "CC0"
API = "https://api.polyhaven.com"
PAGE = "https://polyhaven.com/a/"
#: 取りに行く大きさ。質感は 1k（近くで 1 m あたり数百画素）、空は 2k（写る空はぼけてよい）
TEXTURE_RESOLUTION = "1k"
HDRI_RESOLUTION = "2k"


@dataclass(frozen=True)
class AssetSpec:
    """素材1つ。"""

    #: 道具の中の名前（質感の名前、空は sky）
    key: str
    #: Poly Haven の id
    asset_id: str
    #: texture か hdri
    kind: str
    #: 1枚が表す実物の大きさ [m]。空は None
    size_m: float | None = None


TEXTURES: dict[str, AssetSpec] = {
    "asphalt": AssetSpec("asphalt", "asphalt_02", "texture", 3.0),
    "concrete": AssetSpec("concrete", "concrete_floor_02", "texture", 2.0),
    "grass": AssetSpec("grass", "aerial_grass_rock", "texture", 15.0),
    "plaster": AssetSpec("plaster", "plaster_grey_04", "texture", 1.5),
}

#: 空。雲のある晴れの空で、地面の写っていないもの（puresky）
SKY = AssetSpec("sky", "qwantani_puresky", "hdri")

TEXTURE_NAMES: tuple[str, ...] = tuple(sorted(TEXTURES))
