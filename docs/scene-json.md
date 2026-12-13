# scene.json の形式（版 1）

Python（`scene/build.py`、素材は `scene/assets.py`）が作り、Blender のスクリプト（`render/blender/build_scene.py`）が読む。Blender 側は**置くだけ**で、
計算を足さない（[ADR 0003](adr/0003-geometry-blender-split.md)）。座標はメートル、角度はラジアン（`_deg` で終わる項目は度）。
色は**線形**の RGB（0〜1）。小数は6桁に丸める。

```jsonc
{
  "schema": "massing-render/scene",
  "version": 1,
  "name": "roadside_store",
  "look": "normal",                // normal / white_model
  "render": {"engine": "CYCLES", "width": 1920, "samples": 64},
  "world": {...},                  // 空（下）
  "ground": {"fade_start": 150, "fade_end": 400},
  "materials": {"<名前>": {...}},
  "objects": [{...}],
  "lights": [{...}],
  "cameras": [{...}],
  "ids": {...},                    // 部品ごとの色分け（下）
  "notes": ["書き出しの注意（レポートにも出す）"],
  "assets": [{"asset_id", "name", "authors", "license", "url"}]  // 使った素材（render のときだけ）
}
```

## objects

| 項目 | 中身 |
| --- | --- |
| `name` | Blender のオブジェクトの名前。**このとおりに付ける**（名前つきパースは完全一致で引く） |
| `part` | 名前つきパース・指摘の表で見せる部品の名前（窓枠 `body_glass0_frame` の part は `body_glass0`） |
| `category` | building / facade / roof / sign / site / road / parking / surrounding / entourage / ground |
| `role` | wall / glass / frame / louver / sign / panel / canopy / volume / parapet / coping / roof / sign_board / pole / car / person / tree_crown / tree_trunk / streetlight ほか |
| `material` | `materials` の名前 |
| `vertices` / `faces` | 頂点 `[x, y, z]` と面（頂点の番号の並び、外から見て反時計回り）。地面のほかは閉じた立体 |
| `bevel` | 面取りの幅 [m]。0 なら付けない |
| `emission` | `{"strength", "color"}` か null。看板（色は材料の色）・街灯 |
| `id` / `id_color` | 色分けの番号（0 は名前なし）と、その色（線形。表示変換なしで書くと 8bit の段になる） |
| `emission_gradient` | `{"z0", "z1", "bottom", "top", "color"}` か null。夜のガラス。高さ z0 で bottom、z1 で top の強さ |

## materials

`{"color": [r, g, b], "kind": "opaque" | "glass", "roughness", "metallic", "texture": 名前 | null, "texture_strength", "bump", "texture_files": {...} | null}`

- `texture` は素材集の質感の名前（asphalt・concrete・grass・plaster）。`assets/catalog.py` で Poly Haven（CC0）の素材に結びつける
- `texture_files` は render のときに足す `{"color": 色の地図, "height": 高さの地図 | null, "size_m": 1枚の実物の大きさ}`。取れなかった素材は null（色だけ）
- 素材は「材料の色を保ち、素材の明暗だけ使う」。色 = 材料の色 × (1 + `texture_strength`·(輝度/平均 − 1))
- 形に UV を持たせないので、物の座標を `size_m` で割って箱で貼る。凹凸は素材の高さの地図から作る（法線の地図は使わない）
- 質感と凹凸は、カメラからの距離 `ground.fade_start`〜`fade_end` でなめらかに消す

## lights

| type | 項目 |
| --- | --- |
| SUN | `direction`（光の進む向き）、`rotation_euler`、`strength`、`angle_deg`、`color`、`azimuth_deg`、`elevation_deg` |
| SPOT | `location`、`direction`、`rotation_euler`、`power_w`、`spot_size_deg`、`color`（庇のダウンライト） |
| AREA | `location`、`direction`、`rotation_euler`、`size`（[幅, 高さ]）、`power_w`、`color`（こぼれ明かり） |
| POINT | `location`、`power_w`、`color`（街灯） |

## world

- 昼: `{"mode": "day", "hdri": "sky" | null, "strength", "sky_lights_scene": false, "sun_disc": false, "zenith", "horizon", "ambient": {"color", "strength"}}`
  - 空の画像は、カメラに写る空と映り込みだけに使い、照らさない（影の向きを資料の日時に合わせるため）。
    照らすのは太陽のライトと、影を真っ黒にしない一様な弱い光 `ambient`
  - render のときに `hdri_file`（null なら `zenith`〜`horizon` のグラデーション）、`hdri_rotation_z`（z 軸まわりに回す角度。
    空の画像の太陽を計算した太陽の方位にそろえる）、`hdri_strength`（写る空の中央値を 1 にする強さ）、
    `hdri_clamp`（これより明るい所を切って、空の画像の太陽の円盤を消す）を足す
  - 白模型は `hdri` が null で、色を抑えたグラデーション
- 夜: `{"mode": "night", "zenith": [r, g, b], "horizon": [r, g, b], "strength"}`（日没後の青い時間）

## cameras

`name`・`kind`・`type`（PERSP / ORTHO）・`location`・`rotation_euler`・`direction`・`lens_mm`・`sensor_width_mm`（36）・
`sensor_fit`（HORIZONTAL）・`shift_x`・`shift_y`（横の幅に対する割合）・`ortho_scale`・`resolution`・`clip_start`・`clip_end`・
`hidden_categories`（このカメラで隠す category。正面の平行投影は entourage を隠す）

## ids（部品ごとの色分け）

`{"levels": 6, "parts": [番号 1 の部品, 番号 2 の部品, …], "categories": [各部品の category], "pass": {"view_transform": "Raw", "filter_width": 0.01, "dither": 0, "samples": 1}}`

- Blender は本番の絵と `scene.blend` の後に、全部の物を `id_color` の放射だけの材料にし、光と空を消して、
  `pass` の設定で `<カメラの名前>_ids.png` を書く（[ADR 0008](adr/0008-stage3a-named-and-cleanup.md)）
- 番号 i の色は 8bit で (i // 36 · 51, i // 6 % 6 · 51, i % 6 · 51)。黒（0）は背景と名前なし

## render_result.json（Blender が書く）

`{"images": [{"camera", "file"}], "ids": [{"camera", "file"}], "blend": "scene.blend", "device", "blender_version", "seconds"}`
