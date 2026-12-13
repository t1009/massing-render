# scene.json の形式（版 1）

Python（`scene/build.py`）が作り、Blender のスクリプト（段階2b）が読む。Blender 側は**置くだけ**で、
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
  "notes": ["書き出しの注意（レポートにも出す）"]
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
| `emission` | `{"strength", "color"}` か null。看板・街灯 |
| `emission_gradient` | `{"z0", "z1", "bottom", "top", "color"}` か null。夜のガラス。高さ z0 で bottom、z1 で top の強さ |

## materials

`{"color": [r, g, b], "kind": "opaque" | "glass", "roughness", "metallic", "texture": 名前 | null, "texture_strength", "bump"}`

- `texture` は素材集の質感の名前（asphalt・concrete・grass・plaster・wood など）。段階2b で Poly Haven（CC0）の素材に結びつける
- 素材は「材料の色を保ち、素材の明暗だけ使う」。`texture_strength` がその強さ
- 形に UV を持たせないので、凹凸は素材の高さの地図から作る（法線の地図は使わない）

## lights

| type | 項目 |
| --- | --- |
| SUN | `direction`（光の進む向き）、`rotation_euler`、`strength`、`angle_deg`、`color`、`azimuth_deg`、`elevation_deg` |
| SPOT | `location`、`direction`、`rotation_euler`、`power_w`、`spot_size_deg`、`color`（庇のダウンライト） |
| AREA | `location`、`direction`、`rotation_euler`、`size`（[幅, 高さ]）、`power_w`、`color`（こぼれ明かり） |
| POINT | `location`、`power_w`、`color`（街灯） |

## world

- 昼: `{"mode": "day", "hdri": "sky" | null, "strength", "sky_lights_scene": false, "sun_disc": false}`
  空の画像は、カメラに写る空と映り込みだけに使い、照らさない（影の向きを資料の日時に合わせるため）
- 夜: `{"mode": "night", "zenith": [r, g, b], "horizon": [r, g, b], "strength"}`（日没後の青い時間）

## cameras

`name`・`kind`・`type`（PERSP / ORTHO）・`location`・`rotation_euler`・`direction`・`lens_mm`・`sensor_width_mm`（36）・
`sensor_fit`（HORIZONTAL）・`shift_x`・`shift_y`（横の幅に対する割合）・`ortho_scale`・`resolution`・`clip_start`・`clip_end`・
`hidden_categories`（このカメラで隠す category。正面の平行投影は entourage を隠す）
