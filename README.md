# massing-render

建物の条件ファイル（YAML）から、Blender を画面なしで動かして竣工イメージのパースを書き出す道具。

業務で感じた課題をもとに、自分で書いた仕様書（[docs/spec.md](docs/spec.md)）から一から個人で作ったもの。見本の物件はすべて架空。

> 作成中。いまは段階2a（形・カメラ・光の計算と、Blender に渡す scene.json）まで。Blender での書き出しは段階2b。進め方と決まりは [AGENTS.md](AGENTS.md)。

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
check: roadside_store → 要確認（NG 0・要確認 7・OK 13）
  [要確認] 8 根拠: building.facades[2].z: 仮置き（値 (3.8, 5.2)、M-01: 看板の高さは仮）
  [要確認] 8 根拠: signs[pole_sign].height: 仮置き（値 9、M-01: ポール看板は 9 m 程度）
  ...
レポート: ~/massing-render-work/roadside_store/report.md
```

```sh
massing-render render examples/white_office/site.yaml --scene-only
```

- `render` は check を通してから書き出す。NG があれば書き出さない（`--force` は人に頼まれたときだけ。レポートの先頭に残る）
- 段階2a では `--scene-only` で、Blender に渡す `scene.json`（[形式](docs/scene-json.md)）までを書き出す
- 終わりの番号: 0 = NG なし（render は書き出せた）、1 = NG あり、2 = 入力が壊れている・出力先が使えない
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
| 作業フォルダの環境変数 | `MASSING_RENDER_WORKDIR`（Blender の場所は段階2で `MASSING_RENDER_BLENDER`） |

## テスト

```sh
pytest                 # Blender なしのテスト（GitHub Actions でも回す）
pytest -m blender      # Blender を使うテスト（段階2から。Blender が入った PC で回す）
ruff check . && ruff format --check .
```

面積・建ぺい率・容積率は、手で計算した正解表で確かめる。コードの出力を正解にしない。

## 段階

| No. | 段階 | 状態 |
| --- | --- | --- |
| 1 | 形と確認（条件ファイル、check、レポート、形の計算とテスト） | できた |
| 2a | 書き出しの計算（外装・屋根・カメラ・太陽・添景・夜の光・白模型、scene.json、check の 13） | できた |
| 2b | 書き出し（Blender のスクリプト・素材と空・doctor） | まだ |
| 3 | 修正の往復（名前つきパース、compare、checkback、出力フォルダの片付け） | まだ |
| 4 | 資料から値を取る（intake、pdf、overlay） | まだ |
| 5 | 周りの街並み（aerial、align） | まだ |
| 6 | 任意（finish） | まだ |

## 素材の出典

段階2で素材（Poly Haven、CC0）を使い始めたら、ここに出典と作者を書く。
