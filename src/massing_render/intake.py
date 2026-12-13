"""intake（資料一覧）: 資料フォルダを全部読み、資料一覧・ページの画像と文字の一覧・条件ファイルのひな形を作る。

- ファイルごとに id（ファイル名の図面番号、なければ種類の頭文字と番号）・種類・使い道・読んだか（いつも「読んでいない」。
  読んだかは人が決める）を一覧にする
- 一覧（documents.yaml）が正本。2回目からは、人が書き換えた行とコメントをそのまま残し、新しい資料の行だけを足す。
  フォルダから消えた資料の行は消さずに知らせる
- PDF はページごとの画像と、文字の一覧（位置つき）を作る
- 竣工写真と既存のパースは答え合わせ用（形を取らない）。打合せの記録は見せ方と設計変更の確認用
- 地図は、出典（URL・取得日時）を同じ名前の JSON に書いたものだけを根拠にできる。ないものは注意する
- 2つ以上の資料にある値（高さ・窓の位置・敷地）の突き合わせの候補を出す
- 条件ファイルのひな形は、値を推測せず空け、根拠に資料の id を入れる。人が書いた条件ファイルは上書きしない
- 資料フォルダには何も書かない
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from massing_render.config.documents import DocumentEntry, DocumentIndex
from massing_render.fileio import write_text_atomic
from massing_render.imaging import write_rgb
from massing_render.pdf.doc import Page, PdfError, find_scales
from massing_render.workdir import is_within, repository_root

log = logging.getLogger(__name__)

INDEX = "documents.yaml"
CONFIG = "site.yaml"
WORK = "intake"
#: ページの画像の解像度 [画素/mm] と、長いほうの辺の上限 [画素]
PAGE_PX_PER_MM = 100 / 25.4
PAGE_MAX_PIXELS = 2400

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}
#: 地図になれるファイル。同じ名前の JSON（出典）は資料にしない
MAP_EXT = IMAGE_EXT | {".pdf"}
TEXT_EXT = {".md", ".txt"}
#: 資料にしないファイル（OS や Office の一時ファイル）
SKIP_NAMES = {".ds_store", "thumbs.db", "desktop.ini"}

#: ファイル名から種類を見分ける言葉（先に書いたほうを優先）
NAME_WORDS: list[tuple[str, tuple[str, ...]]] = [
    ("perspective", ("パース", "完成予想", "perspective")),
    ("map", ("地図", "地理院", "map")),
    ("photo", ("写真", "竣工", "photo")),
    ("registry", ("登記", "全部事項", "地積測量")),
    ("minutes", ("打合せ", "打ち合わせ", "議事録", "minutes")),
    ("drawing", ("配置図", "平面図", "立面図", "断面図", "矩計", "求積", "図面")),
]
DRAWING_RE = re.compile(
    r"[^\s、。:：]{0,6}?(配置図|平面図|立面図|断面図|矩計図|求積図|天井伏図|屋根伏図)"
)
#: 中身の文字から見分ける言葉。図面の題（「〇〇図」）と縮尺を、注記の言葉（「登記による」など）より先に見る
TEXT_WORDS: list[tuple[str, tuple[str, ...]]] = [
    ("registry", ("全部事項", "登記事項証明", "地積測量図")),
    ("minutes", ("打合せ", "打ち合わせ", "議事録")),
    ("map", ("地理院",)),
]
USE = {
    "drawing": "shape",
    "registry": "shape",
    "other": "shape",
    "minutes": "presentation",
    "map": "presentation",
    "photo": "reference",
    "perspective": "reference",
}
NOTE = {
    "photo": "答え合わせ用。形は取らない",
    "perspective": "答え合わせ用。形は取らない",
    "minutes": "見せ方（角度・昼夜・色）と、図面の後の設計変更を確かめる",
}
PREFIX = {
    "drawing": "D",
    "registry": "R",
    "minutes": "M",
    "photo": "P",
    "perspective": "V",
    "map": "MAP",
    "other": "X",
}
ID_RE = re.compile(r"^([A-Za-z]{1,4}-?\d{1,4})(?=$|[_\-\s.（(])")

#: 突き合わせる値と、その値が載る資料（題の言葉か種類）
CROSS = [
    ("高さ", ("立面図", "断面図", "矩計")),
    ("窓の位置", ("平面図", "立面図")),
    ("敷地", ("配置図", "概要", "registry")),
]


class IntakeError(Exception):
    """資料一覧を作れない（資料フォルダがない・出力先が使えない）。"""


@dataclass
class Entry:
    """資料1つ。"""

    id: str
    title: str
    kind: str
    use: str
    file: str
    note: str = ""
    pages: int = 0
    #: ページごとの縮尺
    scales: dict[int, list[int]] = field(default_factory=dict)


@dataclass
class IntakeResult:
    out: Path
    entries: list[Entry]
    #: 一覧に足した行の数
    added: int
    messages: list[str]


# --- 見分ける ---------------------------------------------------------------------------------


def guess_kind(name: str, text: str) -> str:
    """ファイル名と中身の文字から種類を見分ける。"""
    lower = name.lower()
    for kind, words in NAME_WORDS:
        if any(w.lower() in lower for w in words):
            return kind
    for kind, words in TEXT_WORDS:
        if any(w in text for w in words):
            return kind
    if DRAWING_RE.search(text) or find_scales([text]):
        return "drawing"
    ext = Path(name).suffix.lower()
    if ext in IMAGE_EXT:
        return "photo"
    if ext in TEXT_EXT:
        return "minutes"
    return "other"


def _title(path: Path, doc_id: str | None, text: str, kind: str) -> str:
    rest = path.stem
    if doc_id and rest.lower().startswith(doc_id.lower()):
        rest = rest[len(doc_id) :]
    rest = rest.strip(" _-（）()")
    if not rest and kind == "drawing":
        m = DRAWING_RE.search(text)
        rest = m.group(0) if m else ""
    if not rest:
        first = next((ln.strip(" #") for ln in text.splitlines() if ln.strip(" #")), "")
        rest = first[:40]
    if kind == "drawing":
        scales = find_scales([text])
        if len(scales) == 1 and f"1/{scales[0]}" not in rest:
            rest = f"{rest} 1/{scales[0]}"
    return rest or path.name


def _files(folder: Path) -> list[Path]:
    """資料のファイル（隠し・一時ファイルと、地図の出典の JSON を除く）。"""
    found = []
    for root, dirs, names in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        # 地図になれるファイル（画像・PDF）の名前（拡張子なし）。同じ名前の JSON は地図の出典
        maps = {Path(n).stem.casefold() for n in names if Path(n).suffix.lower() in MAP_EXT}
        for n in sorted(names):
            if n.startswith((".", "~$")) or n.lower() in SKIP_NAMES:
                continue
            p = Path(root) / n
            if p.suffix.lower() == ".json" and p.stem.casefold() in maps:
                continue
            found.append(p)
    return found


def _map_source(path: Path) -> str | None:
    side = path.with_suffix(".json")
    try:
        data = json.loads(side.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    url, when = data.get("url"), data.get("retrieved")
    return f"{url}（{when}）" if url and when else None


# --- PDF ----------------------------------------------------------------------------------------


def _pdf_text(path: Path, messages: list[str]) -> tuple[str, int, dict[int, list[int]]]:
    """(1ページ目の文字, ページの数, ページごとの縮尺)。読めなければ ("", 0, {})。"""
    try:
        with Page(path, 1) as first:
            count = first.count
            text = "\n".join(first.text_lines())
        scales = {}
        for n in range(1, count + 1):
            with Page(path, n) as pg:
                scales[n] = find_scales(pg.text_lines())
    except PdfError as e:
        messages.append(f"{path.name} を読めません（{e}）")
        return "", 0, {}
    return text, count, scales


def _pdf_pages(path: Path, doc_id: str, count: int, work: Path) -> None:
    """ページの画像（文字が読める向き）と、文字の一覧（位置つき）を書く。"""
    lines = [f"# {doc_id} の文字（{path.name}）", "", "座標は紙の mm（左下が原点、y が上）。", ""]
    for n in range(1, count + 1):
        with Page(path, n) as pg:
            pg.turn = pg.text_turn()
            words = pg.words()
            found = "、".join(f"1/{s}" for s in find_scales(pg.text_lines())) or "見つからない"
            w, h = pg.size
            px = min(PAGE_PX_PER_MM, PAGE_MAX_PIXELS / max(w, h))
            write_rgb(work / "pages" / f"{doc_id}_p{n}.png", pg.render((0, 0, w, h), px))
        lines += [
            f"## {n} ページ（縮尺: {found}）",
            "",
            "| 文字 | x | y |",
            "| --- | ---: | ---: |",
        ]
        lines += [f"| {wd.text.replace('|', '｜')} | {wd.x:.1f} | {wd.y:.1f} |" for wd in words]
        lines.append("")
    write_text_atomic(work / "text" / f"{doc_id}.md", "\n".join(lines))


# --- 一覧 ---------------------------------------------------------------------------------------


def _unique(doc_id: str, used: set[str]) -> str:
    if doc_id.casefold() not in used:
        return doc_id
    k = 2
    while f"{doc_id}-{k}".casefold() in used:
        k += 1
    return f"{doc_id}-{k}"


def _line(e: Entry) -> str:
    """一覧の1行（流れ書き）。"""
    data = {
        "id": e.id,
        "title": e.title,
        "kind": e.kind,
        "use": e.use,
        "read": False,
        "file": e.file,
    }
    if e.note:
        data["note"] = e.note
    text = yaml.safe_dump(
        data, allow_unicode=True, default_flow_style=True, sort_keys=False, width=10**6
    )
    return f"  - {text.strip()}"


def _write_index(
    path: Path, folder: Path, new: list[Entry], work: Path, messages: list[str]
) -> int:
    """一覧を書く。あれば人の書いた所を残して、新しい資料の行を末尾に足す。足した行の数を返す。"""
    if not path.is_file():
        head = [
            "# 資料一覧（intake が作った）。この一覧が正本。",
            "# 読んだら read を true にし、題・種類・使い道を確かめる。条件ファイルの根拠（source）はここの id を指す。",
            f"folder: {json.dumps(str(folder), ensure_ascii=False)}",
            "documents:",
        ]
        write_text_atomic(path, "\n".join(head + [_line(e) for e in new]) + "\n")
        return len(new)
    if not new:
        return 0
    old = path.read_text(encoding="utf-8")
    text = old.rstrip("\n") + "\n" + "\n".join(_line(e) for e in new) + "\n"
    try:
        data = yaml.safe_load(text)
        index = DocumentIndex.model_validate(data)
        ok = len(index.documents) == len(yaml.safe_load(old)["documents"] or []) + len(new)
    except Exception:  # 人の書き方によっては末尾に足せない（documents が最後のキーでないなど）
        ok = False
    if ok:
        write_text_atomic(path, text)
        return len(new)
    side = work / "documents_new.yaml"
    write_text_atomic(side, "documents:\n" + "\n".join(_line(e) for e in new) + "\n")
    messages.append(
        f"{path.name} の末尾に新しい資料を足せないので、{side} に書きました。一覧に移してください"
    )
    return 0


def _read_index(path: Path) -> DocumentIndex | None:
    if not path.is_file():
        return None
    try:
        return DocumentIndex.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    except Exception as e:
        raise IntakeError(
            f"資料一覧 {path} を読めません。直してから読み直してください（{e}）"
        ) from e


# --- 突き合わせとひな形 -----------------------------------------------------------------------------


def _matches(e: DocumentEntry | Entry, word: str) -> bool:
    return e.kind == word or word in e.title


def _cross(entries: list[DocumentEntry]) -> list[tuple[str, list[str]]]:
    out = []
    for what, words in CROSS:
        ids = sorted({e.id for e in entries for w in words if _matches(e, w)})
        out.append((what, ids))
    return out


def _source(entries: list[DocumentEntry], *words: str) -> str:
    for w in words:
        for e in entries:
            if _matches(e, w):
                return f"{e.id}: {e.title}"
    return ""


def _template(name: str, entries: list[DocumentEntry]) -> str:
    site = _source(entries, "配置図")
    reg = _source(entries, "registry")
    elev = _source(entries, "立面図")
    sect = _source(entries, "断面図", "矩計")
    plan = _source(entries, "平面図")
    summary = _source(entries, "概要", "other")
    minutes = _source(entries, "minutes")

    def q(s: str) -> str:
        return json.dumps(s, ensure_ascii=False)

    return f"""# 条件ファイルのひな形（intake が作った）。
# 値（value）は資料を読んで書く。推測の値を書かない。分からない値は、根拠に誰がいつ答えたかを書くか、仮置き（provisional: true）にする。
# 根拠（source）には資料一覧の id と、資料のどこかを書く（例 "A-11: 敷地求積表"）。下の根拠は、題から選んだ候補。
# 値が null のままだと check が足りない所を出す。

name: {q(name)}
description: ""
documents: {INDEX}

site:
  outline: {{value: null, source: {q(site)}}}          # 敷地の角の点 [[x, y], ...]（m、図面の座標）
  registered_area: {{value: null, source: {q(reg)}}}   # 登記の地積（㎡）
  road_edges: []                                       # 道路に面した辺の番号
  north: {{value: null, source: {q(site)}}}            # 真北の向き（度）

law:
  coverage_max: {{value: null, source: {q(summary)}}}          # 建ぺい率の上限（割合。60% は 0.6）
  floor_area_ratio_max: {{value: null, source: {q(summary)}}}  # 容積率の上限（200% は 2.0）
  height_max: {{value: null, source: {q(summary)}}}            # 高さの制限（m）

building:
  outline: {{value: null, source: {q(site)}}}                                  # 建物の外形（m）
  height: {{value: null, source: {q(elev)}, cross: {{value: null, source: {q(sect)}}}}}  # 立面図と断面図で突き合わせる
  floors: {{value: null, source: {q(plan or summary)}}}
  front_edge: 0

cameras:
  - {{name: eye_main, kind: eye}}      # 見せ方は打合せの記録で確かめる: {minutes or "（打合せの記録がない）"}

light:
  when: null                         # 日時（タイムゾーンつき）
  latitude: null
  longitude: null
  mode: day
"""


def _report(r: IntakeResult, entries: list[DocumentEntry], folder: Path) -> str:
    lines = [
        "# 資料一覧の読み取り（intake）",
        "",
        f"- 資料フォルダ: {folder}",
        f"- 資料一覧: [{INDEX}](../{INDEX})（正本。読んだら read を true に）",
        f"- 今回足した資料: {r.added} 件",
    ]
    lines += [f"- 注意: {m}" for m in r.messages]
    lines += [
        "",
        "## 資料",
        "",
        "| id | 題 | 種類 | 使い道 | ページ | 縮尺 | ファイル | メモ |",
        "| --- | --- | --- | --- | ---: | --- | --- | --- |",
    ]
    for e in r.entries:
        sc = "、".join(
            f"p{n}: " + ("・".join(f"1/{s}" for s in v) or "なし") for n, v in e.scales.items()
        )
        lines.append(
            f"| {e.id} | {e.title} | {e.kind} | {e.use} | {e.pages or ''} | {sc} | {e.file} | {e.note} |"
        )
    lines += [
        "",
        "## 突き合わせの候補",
        "",
        "2つ以上の資料にある値は突き合わせる（条件ファイルの cross に書く）。",
        "",
        "| 値 | 資料 |",
        "| --- | --- |",
    ]
    for what, ids in _cross(entries):
        lines.append(
            f"| {what} | {'・'.join(ids) if len(ids) >= 2 else '・'.join(ids) + '（1つしかない）'} |"
        )
    return "\n".join(lines) + "\n"


# --- 入口 ---------------------------------------------------------------------------------------


def intake(folder: Path, out: Path, name: str) -> IntakeResult:
    """資料フォルダを読み、out に資料一覧・ひな形・intake/（ページの画像・文字・報告）を書く。"""
    folder, out = Path(folder).resolve(), Path(out)
    if not folder.is_dir():
        raise IntakeError(f"資料フォルダ {folder} がありません")
    if is_within(out, folder):
        raise IntakeError(
            f"出力先 {out} が資料フォルダ（{folder}）の中です。資料フォルダには書きません"
        )
    repo = repository_root()
    if repo is not None and is_within(out, repo):
        raise IntakeError(f"出力先 {out} がリポジトリの中です")
    work = out / WORK
    for d in (work / "pages", work / "text"):
        d.mkdir(parents=True, exist_ok=True)
    index_path = out / INDEX
    existing = _read_index(index_path)
    messages: list[str] = []
    if (
        existing is not None
        and existing.folder
        and (
            Path(existing.folder).resolve() != folder
            and (index_path.parent / existing.folder).resolve() != folder
        )
    ):
        messages.append(
            f"一覧の資料フォルダ（{existing.folder}）と、今回の資料フォルダ（{folder}）が違います"
        )
    known = {
        (d.file or "").replace("\\", "/").casefold(): d
        for d in (existing.documents if existing else [])
    }
    used = {d.id.casefold() for d in (existing.documents if existing else [])}
    seq: dict[str, int] = {}

    entries: list[Entry] = []
    new: list[Entry] = []
    for path in _files(folder):
        rel = path.relative_to(folder).as_posix()
        m = ID_RE.match(path.stem)
        doc_id = m.group(1).upper() if m else None
        ext = path.suffix.lower()
        pages, text = 0, ""
        scales: dict[int, list[int]] = {}
        prev = known.get(rel.casefold())
        if ext == ".pdf":
            text, pages, scales = _pdf_text(path, messages)
        elif ext in TEXT_EXT:
            try:
                text = path.read_text(encoding="utf-8")[:4000]
            except (OSError, UnicodeDecodeError):
                text = ""
        kind = guess_kind(path.name, text)
        if prev is not None:
            entry = Entry(prev.id, prev.title, prev.kind, prev.use, rel, prev.note, pages, scales)
        else:
            if doc_id is None:
                p = PREFIX[kind]
                seq[p] = seq.get(p, 0) + 1
                while f"{p}-{seq[p]}".casefold() in used:
                    seq[p] += 1
                doc_id = f"{p}-{seq[p]}"
            doc_id = _unique(doc_id, used)
            used.add(doc_id.casefold())
            note = NOTE.get(kind, "")
            if kind == "map":
                src = _map_source(path)
                if src:
                    note = f"出典: {src}"
                else:
                    note = "出典（URL・取得日時）がない。保存が認められた地図か確かめ、同じ名前の JSON に出典を書くまで根拠に書かない"
                    messages.append(
                        f"{rel}: 地図の出典（URL・取得日時）がありません。根拠に書けません"
                    )
            entry = Entry(
                doc_id,
                _title(path, m.group(1) if m else None, text, kind),
                kind,
                USE[kind],
                rel,
                note,
                pages,
                scales,
            )
            new.append(entry)
        if pages:
            _pdf_pages(path, entry.id, pages, work)
        for n, sc in scales.items():
            if len(sc) >= 2:
                messages.append(
                    f"{entry.id} の {n} ページに縮尺が2つ以上あります（"
                    + "、".join(f"1/{s}" for s in sc)
                    + "）。注記の別の縮尺と取り違えないよう、表題欄の縮尺を確かめてください"
                )
        entries.append(entry)

    present = {e.file.casefold() for e in entries}
    for key, listed in known.items():
        if key and key not in present:
            messages.append(
                f"{listed.id}（{listed.file}）は資料フォルダにありません。一覧の行は消していません"
            )

    added = _write_index(index_path, folder, new, work, messages)
    final = _read_index(index_path)
    all_entries = list(final.documents) if final else []
    config_path = out / CONFIG
    template = _template(name, all_entries)
    if config_path.exists():
        write_text_atomic(work / "site_template.yaml", template)
        messages.append(
            f"{CONFIG} があるので上書きせず、ひな形を {WORK}/site_template.yaml に書きました"
        )
    else:
        write_text_atomic(config_path, template)
    result = IntakeResult(out, entries, added, messages)
    write_text_atomic(work / "report.md", _report(result, all_entries, folder))
    log.info("資料 %d 件（足した %d 件）", len(entries), added)
    return result
