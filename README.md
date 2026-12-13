# massing-render

建物の条件ファイル（YAML）から、Blender を画面なしで動かして竣工イメージのパースを書き出す道具。

業務で感じた課題をもとに、自分で書いた仕様書（[docs/spec.md](docs/spec.md)）から一から個人で作ったもの。見本の物件はすべて架空。

> 作成中。いまは段階3a（名前つきパースと出力フォルダの片付け）まで。進め方と決まりは [AGENTS.md](AGENTS.md)。

| 目の高さ（ロードサイドの店舗） | 鳥瞰（ロードサイドの店舗） |
| --- | --- |
| ![目の高さ](docs/images/roadside_store_eye_front.jpg) | ![鳥瞰](docs/images/roadside_store_aerial_se.jpg) |
| **白模型（事務所、目の高さ）** | **白模型（事務所、鳥瞰）** |
| ![白模型の目の高さ](docs/images/white_office_eye_corner.jpg) | ![白模型の鳥瞰](docs/images/white_office_aerial_sw.jpg) |
| **名前つきパース（事務所）** | **名前つきパース（ロードサイドの店舗）** |
| ![名前つきパース](docs/images/white_office_eye_corner_named.jpg) | ![名前つきパース](docs/images/roadside_store_eye_front_named.jpg) |

どれも見本の条件ファイル（架空の物件）から `massing-render render` で書き出したもの（Blender 5.3.1、Cycles）。

## このリポジトリで見せること

| 見せること | どこを見ればよいか |
| --- | --- |
| 寸法を資料の値どおりに扱い、根拠のない値・仮置きの値を機械的に洗い出す | [config/sourced.py](src/massing_render/config/sourced.py)、[check/rules.py](src/massing_render/check/rules.py) の 8〜11 |
| 形の計算を Blender の外に置き、手で計算した正解表でテストする | [geometry/](src/massing_render/geometry/)、[tests/test_geometry_polygon.py](tests/test_geometry_polygon.py)、[tests/test_geometry_measure.py](tests/test_geometry_measure.py) |
| 境界の値（建ぺい率ちょうど、敷地の辺にぴったり接する建物、凹んだ敷地）を意識した判定 | [tests/test_check_rules.py](tests/test_check_rules.py) |
| 壊れた入力を、パス・行番号・日本語の説明でまとめて止める | [config/load.py](src/massing_render/config/load.py)、[tests/test_config_model.py](tests/test_config_model.py) |
| 実務の落とし穴への手当て（YAML の `on` が真偽値になる、同じキーの上書き、Windows の大文字小文字、cp932） | [docs/adr/](docs/adr/) |
| カメラ・太陽・外装・屋根を Blender の外で計算し、Blender には置くだけの JSON を渡す | [geometry/camera.py](src/massing_render/geometry/camera.py)、[geometry/sun.py](src/massing_render/geometry/sun.py)、[docs/scene-json.md](docs/scene-json.md) |
| 立体が閉じていて外を向くことを、体積の手計算で確かめる | [tests/test_geometry_mesh.py](tests/test_geometry_mesh.py)、[tests/test_geometry_parts.py](tests/test_geometry_parts.py) |
| Blender の落とし穴（空の画像の向き、遠くの地面の縞）を、書き出した画像を測るテストで確かめる。直す前の状態で外れることも同じテストで確かめる | [tests/test_blender.py](tests/test_blender.py)、[render/blender/build_scene.py](src/massing_render/render/blender/build_scene.py) |
| 同じフォルダへの書き出し直しで起きる事故（古い絵が新しい名前で読まれる・本番の絵が消える）を、1つずつ再現するテストで防ぐ | [render/outputs.py](src/massing_render/render/outputs.py)、[tests/test_outputs.py](tests/test_outputs.py) |
| 部品ごとの色分けで名前を引く。色の戻りを、正しい設定と欠けた設定の両方で書き出して測る | [render/ids.py](src/massing_render/render/ids.py)、[render/named.py](src/massing_render/render/named.py)、[tests/test_blender.py](tests/test_blender.py) |
| 素材を初回だけ取ってきて取り置く。通信がなくても書き出せ、使った素材と作者をレポートに出す | [assets/polyhaven.py](src/massing_render/assets/polyhaven.py)、[assets/hdr.py](src/massing_render/assets/hdr.py) |
| 設計の判断を短く記録する | [docs/adr/](docs/adr/) |

## 使い方

Python 3.12 以上。

```sh
python -m venv .venv
.venv/Scripts/activate          # Windows（Linux・macOS は source .venv/bin/activate）
pip install -e ".[dev]"

massing-render check examples/roadside_store/site.yaml
```

```text
check: roadside_store → 要確認（NG 0・要確認 7・OK 14）
  [要確認] 8 根拠: building.facades[2].z: 仮置き（値 (3.8, 5.2)、M-01: 看板の高さは仮）
  [要確認] 8 根拠: signs[pole_sign].height: 仮置き（値 9、M-01: ポール看板は 9 m 程度）
  ...
レポート: ~/massing-render-work/roadside_store/report.md
```

```sh
massing-render doctor                                         # この PC で動かせるか
massing-render render examples/roadside_store/site.yaml --preview   # 下見（横 640 画素・数秒）
massing-render render examples/roadside_store/site.yaml             # 書き出し
```

- `render` は check を通してから書き出す。NG があれば書き出さない（`--force` は人に頼まれたときだけ。レポートの先頭に残る）
- 書き出すもの: カメラごとの `<カメラの名前>.png`、名前つきパース `_named.png`、作業用の画像（部品ごとの色分け `_ids.png`・建物の範囲 `_mask.png`）、
  `scene.blend`、Blender に渡した `scene.json`（[形式](docs/scene-json.md)）、`blender.log`、書き出せたときの記録 `render_manifest.json`、`report.md`
- 同じフォルダに書き出し直すときは、前の作業用の画像を `_work/` へ退けてから書き、書き出せたら捨てる。
  失敗したら、名前の一覧が同じで本番の絵が書き換わっていないものだけ戻す。前にあって今回ないカメラの絵は書き出せた後に消す
  （[ADR 0008](docs/adr/0008-stage3a-named-and-cleanup.md)）
- Blender は環境変数 `MASSING_RENDER_BLENDER` で指定する。なければ決まった場所（Windows は `Program Files\Blender Foundation`）の新しい版を使う。試した版は 5.3.1
- 素材（Poly Haven、CC0）は初回に取ってきて、`MASSING_RENDER_ASSETS`（既定は作業フォルダの `.assets`）に取り置く。
  `--offline` なら取りに行かず、取り置きにない素材は色だけ・空はグラデーションにする
- `--scene-only` は Blender を動かさず、`scene.json` までを書く（素材も取りに行かない）
- `doctor` は Python・部品・Blender・出力先・通信・素材の取り置きを確かめ、NG・注意・OK で出す
- 終わりの番号: 0 = NG なし（render は書き出せた）、1 = NG あり、2 = 入力が壊れている・出力先が使えない・Blender が動かない
- 出力は作業フォルダ（環境変数 `MASSING_RENDER_WORKDIR`、既定 `~/massing-render-work`）の `<物件の名前>/` に書く。
  `--out` でも指定できる。リポジトリの中と資料フォルダの中には書かない
- レポート（Markdown）には、判定の表・計算した値・全部の値の「値・根拠・状態」の一覧を出す

## 条件ファイル

見本は2つ（どちらも架空の物件）。冒頭に、check の答えの手計算を書いてある。

- [examples/roadside_store/site.yaml](examples/roadside_store/site.yaml): ロードサイドの店舗（ガラス・庇・ルーバー・看板・ポール看板・駐車場）
- [examples/white_office/site.yaml](examples/white_office/site.yaml): 白模型の事務所（5階建ての箱と塔屋、仮置きのまま書き出す）

値は「値と根拠」で書く（[ADR 0002](docs/adr/0002-sourced-values.md)）。

```yaml
height: {value: 6.0, source: "A-05: 南立面 本体天端"}                    # 確定
height: {value: 9.0, source: "M-01: 打合せ", provisional: true}         # 仮置き → 要確認
height: 6.0                                                             # 根拠なし → 要確認
height: {value: 6.0, source: A-05, cross: {value: 6.0, source: A-06}}   # 突き合わせ
```

根拠の `A-05` などは資料一覧（[examples/roadside_store/documents.yaml](examples/roadside_store/documents.yaml)）の id。
読んでいない資料を根拠に書くと NG になる。

### spec の名前から決め直したもの

spec の名前は例なので、次のように決めた。

| spec | このリポジトリ |
| --- | --- |
| 名前・説明 | `name`（半角英数字と `_` `-`）・`description` |
| 敷地（角の点の並び・登記の面積・道路に面した辺・真北の向き） | `site.outline`・`site.registered_area`・`site.road_edges`・`site.north`。資料の敷地面積は `site.area` |
| 法令（建ぺい率・容積率・高さの制限） | `law.coverage_max`（割合。60% は 0.6）・`law.floor_area_ratio_max`（200% は 2.0）・`law.height_max` |
| 建物（外形・高さ・階数・正面の辺） | `building.outline`・`height`・`floors`・`front_edge`。資料の延床面積・建築面積は `floor_area`・`building_area` |
| 外装 | `building.facades[]`（`edge`・`along`・`z`・`kind`: glass / canopy / louver / sign / panel・ガラスを割る枚数 `panes`・壁からの出 `depth`・ルーバーの間隔 `pitch`） |
| 立体 | `volumes[]`（`kind`: box / upper_floor / penthouse / canopy / piloti_roof / annex、`outline` か `inset`、`bottom`・`top`、外周の壁だけなら `shell`、本体の外に出る理由 `reason`、建築面積に入れるか `in_building_area`） |
| 屋根 | `roofs[]`（`on`・`parapet_top`・`slope: {edge, start, end}`） |
| 看板 | `signs[]`（ポール看板。`position`・`height`・`board`） |
| 駐車場 | `parking.rows[]`（`origin`・`angle`・`count`・`width`・`depth`）、資料の台数 `parking.count` |
| 道路・歩道 | `roads[]`（`kind`: road / sidewalk、`step`） |
| 周りの建物 | `surroundings[]` |
| 材料 | `materials`（`color` は #RRGGBB、`texture`・`texture_strength`・`bump`）。`mr_` で始まる名前は道具の既定なので使えない |
| カメラ | `cameras[]`（`kind`: eye / aerial / front_ortho / free、`aspect`、`lens_mm`。目の高さは `distance`・`offset`・`horizon`、鳥瞰は `azimuth`・`elevation`・`distance`、自由は `position`・`target`） |
| 光 | `light`（`when` はタイムゾーンつきの日時、`latitude`・`longitude`、`mode`: day / night） |
| 見た目 | `look`（normal / white_model） |
| 添景 | `entourage`（車を置く割合 `cars`・乱数の種 `seed`・人 `people`・木 `trees`・電柱 `utility_poles`・`pole_spacing`） |
| 書き出しの設定 | `render`（`width`・`samples`） |
| 資料一覧 | `documents`（資料一覧のファイルへのパス） |
| 作業フォルダの環境変数 | `MASSING_RENDER_WORKDIR`。Blender の場所は `MASSING_RENDER_BLENDER`、素材の取り置きは `MASSING_RENDER_ASSETS` |
| 素材集の質感の名前 | `asphalt`・`concrete`・`grass`・`plaster`（[ADR 0007](docs/adr/0007-stage2b-blender.md)）。板（wood）は縞になるので入れない |
| 下見・通信しない指定 | `render --preview`・`render --offline` |

## テスト

```sh
pytest                 # Blender なしのテスト（GitHub Actions でも回す）
pytest -m blender      # Blender を使うテスト（Blender が入った PC で回す。1分ほど）
ruff check . && ruff format --check .
```

面積・建ぺい率・容積率は、手で計算した正解表で確かめる。コードの出力を正解にしない。

## 段階

| No. | 段階 | 状態 |
| --- | --- | --- |
| 1 | 形と確認（条件ファイル、check、レポート、形の計算とテスト） | できた |
| 2a | 書き出しの計算（外装・屋根・カメラ・太陽・添景・夜の光・白模型、scene.json、check の 13） | できた |
| 2b | 書き出し（Blender のスクリプト・素材と空・doctor） | できた |
| 3a | 名前つきパース、出力フォルダの片付け | できた |
| 3b | compare、checkback | まだ |
| 4 | 資料から値を取る（intake、pdf、overlay） | まだ |
| 5 | 周りの街並み（aerial、align） | まだ |
| 6 | 任意（finish） | まだ |

## 素材の出典

素材は [Poly Haven](https://polyhaven.com/) のもの（すべて CC0）。リポジトリには入れず、初回の render で取ってくる。

| 使い道 | 素材 | 作者 |
| --- | --- | --- |
| 空 | [Qwantani (Pure Sky)](https://polyhaven.com/a/qwantani_puresky) | Greg Zaal、Jarod Guest |
| 草地（地面） | [Aerial Grass Rock](https://polyhaven.com/a/aerial_grass_rock) | Rob Tuytel |
| アスファルト（道路・駐車場） | [Asphalt 02](https://polyhaven.com/a/asphalt_02) | Rob Tuytel |
| コンクリート（歩道） | [Concrete Floor 02](https://polyhaven.com/a/concrete_floor_02) | Rob Tuytel |
| 左官の壁 | [Plaster Grey 04](https://polyhaven.com/a/plaster_grey_04) | Rob Tuytel |

README の絵も、これらの素材を使って書き出した。
