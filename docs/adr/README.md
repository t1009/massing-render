# 設計の判断（ADR）

なぜそう決めたかを短く残す。1つの判断を1つのファイルにする。

| No. | 判断 |
| --- | --- |
| [0001](0001-package-layout.md) | パッケージの分け方 |
| [0002](0002-sourced-values.md) | 値と根拠の書き方、辺の番号 |
| [0003](0003-geometry-blender-split.md) | 形の計算と Blender の分け方 |
| [0004](0004-stage1-check-rules.md) | 段階1の判定の決め（shapely・建築面積・許容差・高さ・作業フォルダ） |
| [0005](0005-names.md) | 名前の決まり |
| [0006](0006-stage2a-scene.md) | 段階2a: 形・カメラ・光の計算と scene.json |
| [0007](0007-stage2b-blender.md) | 段階2b: Blender での書き出し・素材と空・doctor |
| [0008](0008-stage3a-named-and-cleanup.md) | 段階3a: 名前つきパースと出力フォルダの片付け |
| [0009](0009-stage3b-compare-checkback.md) | 段階3b: compare・checkback と、画像処理を OpenCV・NumPy に |
| [0010](0010-stage4a-intake-pdf.md) | 段階4a: intake・pdf と PDF の部品（pdfplumber・pypdfium2）、ページの向き |
| [0011](0011-mypy.md) | 型チェック（mypy）の厳しさと外すもの |
