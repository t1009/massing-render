"""道具が自分で使う名前と、出力のファイル名の接尾辞。

条件ファイルの名前の検査（config.names）と、書き出し（段階2以降）の両方がここを見る。
名前の比較は、Windows がファイル名の大文字小文字を区別しないので、すべて casefold してから行う。
"""

#: 道具が自分で使う部品の名前。条件ファイルの部品には使えない。
#: 道具は本体の窓枠を ``body_frame`` のように「予約名 + 区切り + 何か」で名づけるので、
#: 予約名に区切りつきで続く名前も使えない。
RESERVED_PART_NAMES: frozenset[str] = frozenset(
    {
        "body",  # 本体
        "sign",  # 外装の看板
        "site",
        "ground",
        "road",
        "sidewalk",
        "parking",
        "sky",
        "sun",
        "car",
        "person",
        "tree",
        "utility_pole",  # 電柱（pole だと pole_sign を止めてしまう）
        "streetlight",
    }
)

#: 名前の区切り。``tower`` と ``tower_roof`` のように、区切りで続く名前は取り違えのもとになる。
NAME_SEPARATORS: tuple[str, ...] = ("_", "-")

#: カメラごとの出力ファイル名の接尾辞（``<カメラ名><接尾辞>.png``）。
#: カメラ名がこれで終わると、別のカメラの作業用の画像と紛れる。
OUTPUT_SUFFIXES: tuple[str, ...] = ("_named", "_ids", "_mask", "_work")

#: 道具の既定の材料の名前の頭。条件ファイルの材料には使えない。
DEFAULT_MATERIAL_PREFIX = "mr_"


def fold(name: str) -> str:
    """大文字小文字をそろえる（比較用）。"""
    return name.casefold()


def is_suffixed(base: str, other: str) -> bool:
    """other が base に区切りつきの接尾辞を足した名前なら True（大文字小文字は区別しない）。"""
    b, o = fold(base), fold(other)
    return any(o.startswith(b + sep) for sep in NAME_SEPARATORS)
