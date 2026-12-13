# massing-render

[![test](https://github.com/t1009/massing-render/actions/workflows/test.yml/badge.svg)](https://github.com/t1009/massing-render/actions/workflows/test.yml)
English: [README.en.md](README.en.md)

建物の条件ファイル（YAML）から、Blender を画面なしで動かして竣工イメージのパースを書き出す道具。

業務で感じた課題をもとに、自分で書いた仕様書（[docs/spec.md](docs/spec.md)）から一から個人で作ったもの。見本の物件はすべて架空。

> 作成中。いまは段階4a（資料一覧の intake、図面から寸法を読む pdf）まで。進め方と決まりは [AGENTS.md](AGENTS.md)。

| 目の高さ（ロードサイドの店舗） | 鳥瞰（ロードサイドの店舗） |
| --- | --- |
| ![目の高さ](docs/images/roadside_store_eye_front.jpg) | ![鳥瞰](docs/images/roadside_store_aerial_se.jpg) |
| **白模型（事務所、目の高さ）** | **白模型（事務所、鳥瞰）** |
| ![白模型の目の高さ](docs/images/white_office_eye_corner.jpg) | ![白模型の鳥瞰](docs/images/white_office_aerial_sw.jpg) |
| **名前つきパース（事務所）** | **名前つきパース（ロードサイドの店舗）** |
| ![名前つきパース](docs/images/white_office_eye_corner_named.jpg) | ![名前つきパース](docs/images/roadside_store_eye_front_named.jpg) |

どれも見本の条件ファイル（架空の物件）から `massing-render render` で書き出したもの（Blender 5.3.1、Cycles）。

### 修正の往復（checkback と compare）

名前つきパース（鳥瞰）に手書きで指摘を書き込んで返してもらい（左。見本は [make_annotated.py](examples/white_office/make_annotated.py) で作った、
余白つき・縮小・JPEG の画像）、`massing-render checkback` で書き込みを1つずつ取り出して番号を振り、下の部品を表にする（右）。
どのカメラの絵かは自動で決めた（aerial_sw の差 0.7%、ほかのカメラは 11〜30%）。

| 返ってきた書き込み | checkback の番号つきの絵 |
| --- | --- |
| ![書き込み](docs/images/white_office_annotated.jpg) | ![番号つき](docs/images/white_office_checkback_numbered.jpg) |

checkback が書いた表（`checkback.md`。「指摘」「どうする」は人が切り抜きを見て書く欄）:

| 番号 | 下の部品 | 位置 | 指摘 | どうする |
| --- | --- | --- | --- | --- |
| [1] | penthouse、roof_main | 上（x 1240, y 123） |  |  |
| [2] | なし（近いのは north_bldg） | 左上（x 244, y 348） |  |  |
| [3] | entrance_canopy、streetlight_01、utility_pole_01 | 中央（x 1195, y 667） |  |  |

指摘を受けて条件ファイルを直し（[white_office_v2](examples/white_office_v2/site.yaml): 庇の出 2.5 → 4 m、塔屋 +1 m）、書き出し直して
`massing-render compare` で前の版と並べる。

![前の版と直した版](docs/images/white_office_aerial_sw_compare.jpg)

### 図面から寸法を読む（intake と pdf）

見本の資料フォルダ（[make_documents.py](examples/white_office/make_documents.py) が `site.yaml` の値から作る架空の図面 PDF など）を
`massing-render intake` で一覧にし、`massing-render pdf` で南立面図の範囲を拡大して、線の位置をメートルで出す。
南立面図は縦の紙に `/Rotate 90` で描いた PDF（CAD の書き出しでよくある形）で、表示の向きに起こして読む。
青は実線、灰色は文字の枠かもしれない線（RFL などの記号の枠を、屋上の高さと読み違えないように印を付ける）。

![南立面図の拡大画像](docs/images/white_office_A-21_zoom.jpg)

`pdf.md` から（縮尺 1/200 は図面の文字から。GL は H22 の 14.000 m）:

| 番号 | 位置 [m] | GL から | 注 |
| --- | ---: | ---: | --- |
| H3 | 37.500 | 23.5 m（塔屋のパラペット天端） |  |
| H6 | 34.600 | 20.6 m（パラペット天端） |  |
| H7 | 34.400 |  | 文字「RFL」の枠の線かもしれない |
| H10 | 33.500 | 19.5 m（RFL） |  |

intake の報告（`intake/report.md`）から:

| id | 題 | 種類 | 使い道 | 縮尺 |
| --- | --- | --- | --- | --- |
| A-21 | 南立面図 1/200 | drawing | shape | p1: 1/200 |
| A-31 | 断面図 | drawing | shape | p1: 1/50・1/200（注記の別の縮尺。題に縮尺を付けず、注意を出す） |
| R-11 | 登記事項（土地）全部事項の写し | registry | shape | p1: なし |
| M-11 | 打合せ記録 2026-12-02（基本計画） | minutes | presentation |  |

突き合わせの候補も出す（高さ: A-21・A-22・A-31、敷地: A-11・B-11・R-11）。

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
| 手書きの指摘を、縮小・JPEG・余白・画面の写しでも取り出し、下の部品を引く。位置合わせは OpenCV（SIFT と回転・等倍の拡大縮小・平行移動だけの合わせ）、事故（ぼやけを拾う・文字が割れる・端が消える・別の版や切れた絵で黙って間違える）を1つずつテストで再現 | [checkback/](src/massing_render/checkback/)（[align.py](src/massing_render/checkback/align.py)・[notes.py](src/massing_render/checkback/notes.py)）、[tests/test_checkback.py](tests/test_checkback.py)、[ADR 0009](docs/adr/0009-stage3b-compare-checkback.md) |
| 図面 PDF から寸法を線の座標で読む。回ったページ・横倒しの図面・縮尺が2つ・文字の枠・分かれた破線を、1つずつテストで再現。見本の図面の高さを手計算と比べる | [pdf/doc.py](src/massing_render/pdf/doc.py)、[pdf/read.py](src/massing_render/pdf/read.py)、[pdf/lines.py](src/massing_render/pdf/lines.py)、[pdf/frames.py](src/massing_render/pdf/frames.py)、[tests/test_pdf.py](tests/test_pdf.py)、[tests/test_examples_documents.py](tests/test_examples_documents.py)、[ADR 0010](docs/adr/0010-stage4a-intake-pdf.md) |
| 資料フォルダから一覧（正本）を作り、人が直した一覧を読み直しで消さない | [intake.py](src/massing_render/intake.py)、[tests/test_intake.py](tests/test_intake.py) |
| 前の版と並べる。作り直すときに、前に作った並べ図だけを片付け、資料フォルダには書かない | [compare.py](src/massing_render/compare.py)、[tests/test_compare.py](tests/test_compare.py) |
| 素材を初回だけ取ってきて取り置く。通信がなくても書き出せ、使った素材と作者をレポートに出す | [assets/polyhaven.py](src/massing_render/assets/polyhaven.py)、[assets/hdr.py](src/massing_render/assets/hdr.py) |
| 設計の判断を短く記録する。判断に使う数字は、根拠（測った値か、測っていないか）と一緒に一覧にする | [docs/adr/](docs/adr/)、[docs/thresholds.md](docs/thresholds.md) |
| AI エージェント（Claude Code）と、決まりを決めて作る | 下の「Claude Code との作り方」、[AGENTS.md](AGENTS.md) |

## Claude Code との作り方

コードは AI エージェント（Claude Code）と一緒に書いた。持ち主は仕様書（[docs/spec.md](docs/spec.md)）と開発の決まり（[AGENTS.md](AGENTS.md)）を書き、
全体の設計・部品の選び方・段階の分け方を決め、段階ごとに結果（絵・表・テスト）を見て次に進むかを決めた。
Claude Code は決まりの中で、テスト・コード・設計の記録（ADR）を書き、段階ごとに止まって報告した。

決まりの要点:

- 段階ごとに作り、テストが通ったらコミットして止まる。最初の段階の前に全体の設計を出し、了承を取る
- テストを先に書く。面積などの正解は手で計算した表にし、コードの出力を正解にしない
- 事故（出力フォルダの片付けで本番の絵が消える、など）は、再現するテストを先に書いてから防ぐ
- バグは、直す前に落ちるテストを書き、[バグ台帳](AGENTS.md#バグ台帳)に残す（いま 23 件）。
  たとえば BUG-004 は、PDF の回ったページの読み方と見本の図面の作り方で同じ種類の思い込みをしていて、
  2つが打ち消し合って数字だけは合っていた。拡大画像を見て気づいた
- 公開の前に、書いたのとは別のエージェントにコードを読ませた。見つかった 13 件（BUG-007〜016 と、出力先・速さ・エラーの言葉）も、
  1件ずつ落ちるテストを書いてから直した。後から足したハッチングと太い線も、もう一度別のエージェントに読ませて直した（BUG-017〜023）
- 設計の判断は [ADR](docs/adr/) に、判断に使う数字は[一覧](docs/thresholds.md)に残す
- 「動いた」と書くのは実際に動かしたものだけ。Blender の部分は Blender の入った PC で動かして確かめる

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

# 資料から値を取る
massing-render intake 資料フォルダ --name white_office                  # 資料一覧・ページの絵・ひな形
massing-render pdf 図面.pdf --box 60,50,300,200                         # 範囲を拡大し、線の位置をメートルで

# 修正の往復
massing-render checkback ~/massing-render-work/white_office 返ってきた画像.jpg   # 指摘を読む
massing-render compare ~/massing-render-work/white_office ~/massing-render-work/white_office_v2   # 並べる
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
- `checkback 書き出しフォルダ 書き込みの画像 [--camera] [--out]`: どのカメラの絵かは自動で決める（決められなければカメラ名と原因の候補を出して止める）。
  出力は既定で `<書き出しフォルダ>/checkback_<画像の名前>/` に、切り抜き `note_01.png`…・番号つきの絵 `numbered.png`・表 `checkback.md`。
  表の「指摘」「どうする」は人が切り抜きを見て書く欄で、書き込んだ表は読み直しても上書きしない。PDF は段階4b で読めるようにする
- `compare 前 今 [--out]`: 書き出しフォルダどうし（カメラごと、名前つきどうしも）か、画像どうし（竣工写真や外注のパースと今の絵）を左右に並べる。
  既定の出力先は今の版の書き出しフォルダの中の `compare/`。書き出しフォルダ自身と資料フォルダには書かない
- `intake 資料フォルダ [--name] [--out]`: 出力は `<作業フォルダ>/<名前>/` に、資料一覧 `documents.yaml`（正本。あれば足りない資料だけ足す）、
  条件ファイルのひな形 `site.yaml`（あれば上書きせず `intake/site_template.yaml`）、`intake/` にページの絵・文字・報告 `report.md`。
  一覧の `folder:` が資料フォルダを指し、render はそこに書かない
- `pdf 図面.pdf [--page] [--box x0,y0,x1,y1] [--scale] [--rotate] [--out]`: 範囲は図面の向きの紙の mm（左下が原点、y が上）。
  出力は既定で作業フォルダの `pdf/<ファイル名>_<8桁>_p<ページ>/`（8桁は PDF のパスから決める。別の物件の同じ名前の図面と重ならない）に、拡大画像 `zoom.png`・表 `pdf.md`・`pdf.json`。
  縮尺はページ全体の文字から探し、2つ以上あれば決めずに `--scale` を求める。縦横の線（H・V）のほかに、斜めの線（D。敷地の斜めの辺など）を端の座標・長さ・角度で出す。断面の壁などのハッチング（間隔のそろった平行な線の並び）は D に入れず、HT として1行にまとめる。塗った細い四角形で書き出された太い線は、縁の2本でなく真ん中の1本と幅にする。
  曲線（円・円弧）は線にしない
- 終わりの番号: 0 = NG なし（render は書き出せた）、1 = NG あり（checkback は書き込みが1つも取れない）、2 = 入力が壊れている・出力先が使えない・Blender が動かない
- 出力は作業フォルダ（環境変数 `MASSING_RENDER_WORKDIR`、既定 `~/massing-render-work`）の `<物件の名前>/` に書く。
  `--out` でも指定できる。リポジトリの中と資料フォルダの中には書かない
- レポート（Markdown）には、判定の表・計算した値・全部の値の「値・根拠・状態」の一覧を出す

## 条件ファイル

見本は3つ（どれも架空の物件）。冒頭に、check の答えの手計算を書いてある。

- [examples/roadside_store/site.yaml](examples/roadside_store/site.yaml): ロードサイドの店舗（ガラス・庇・ルーバー・看板・ポール看板・駐車場）
- [examples/white_office/site.yaml](examples/white_office/site.yaml): 白模型の事務所（5階建ての箱と塔屋、仮置きのまま書き出す）
- [examples/white_office_v2/site.yaml](examples/white_office_v2/site.yaml): 白模型の事務所の、指摘を受けて直した版（compare の見本）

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
| 並べ図 | `compare`。出力 `<カメラ>_compare.png`・`<カメラ>_named_compare.png`・`<今>_vs_<前>.png`、印 `compare_manifest.json` |
| 資料一覧 | `intake`。一覧 `documents.yaml`（`folder:` で資料フォルダを指す）、ひな形 `site.yaml`、`intake/report.md`（[ADR 0010](docs/adr/0010-stage4a-intake-pdf.md)） |
| 図面から寸法を読む | `pdf`。範囲 `--box`（mm）、出力 `zoom.png`・`pdf.md`・`pdf.json` |
| 指摘の読み取り | `checkback`。出力先 `checkback_<画像の名前>/`、表 `checkback.md`、印 `checkback_manifest.json`（[ADR 0009](docs/adr/0009-stage3b-compare-checkback.md)） |

## テスト

```sh
pytest                 # Blender なしのテスト（GitHub Actions でも回す）
pytest -m blender      # Blender を使うテスト（Blender が入った PC で回す。1分ほど）
ruff check . && ruff format --check .
mypy                   # 型チェック（src。CI でも回す）
```

面積・建ぺい率・容積率は、手で計算した正解表で確かめる。コードの出力を正解にしない。

## 段階

| No. | 段階 | 状態 |
| --- | --- | --- |
| 1 | 形と確認（条件ファイル、check、レポート、形の計算とテスト） | できた |
| 2a | 書き出しの計算（外装・屋根・カメラ・太陽・添景・夜の光・白模型、scene.json、check の 13） | できた |
| 2b | 書き出し（Blender のスクリプト・素材と空・doctor） | できた |
| 3a | 名前つきパース、出力フォルダの片付け | できた |
| 3b | compare、checkback | できた |
| 4a | 資料から値を取る（見本の図面、intake、pdf） | できた |
| 4b | 重ね図（overlay）、checkback の PDF | まだ |
| 5 | 周りの街並み（aerial、align） | まだ |
| 6 | 任意（finish） | まだ |

## 使っている部品

pydantic（条件ファイルの型）、PyYAML、shapely（面積・包含の計算）、NumPy・OpenCV（画像処理・位置合わせ）、Pillow（文字）、
pdfplumber（PDF の文字と線）・pypdfium2（PDF を絵に）。見本とテストの PDF は reportlab（開発用）で作る。
Blender は別に入れる（試した版は 5.3.1）。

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
