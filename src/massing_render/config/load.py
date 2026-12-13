"""条件ファイルの読み込み。

壊れた入力は、どこの（パスと行番号）・何が悪いかを日本語で、まとめて出して止める。

YAML の読み方で2つ気をつけている。

- PyYAML（YAML 1.1）は ``on`` ``off`` ``yes`` ``no`` を真偽値に読み替える。屋根の ``on: body`` が
  ``True: body`` になってしまうので、真偽値は ``true`` ``false`` だけにする
- PyYAML は同じキーが2回あると、黙って後の値で上書きする。書き間違いに気づけないので止める
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ValidationError
from yaml.constructor import ConstructorError
from yaml.nodes import MappingNode, Node, SequenceNode

from massing_render.config.documents import DocumentIndex
from massing_render.config.model import Config

log = logging.getLogger(__name__)


class ConfigError(Exception):
    """条件ファイル（または資料一覧）を読めないときのエラー。messages は1行ずつの問題。"""

    def __init__(self, messages: list[str], source: Path | None = None):
        self.messages = messages
        self.source = source
        super().__init__(str(self))

    def __str__(self) -> str:
        head = f"{self.source} を読めません" if self.source else "条件ファイルを読めません"
        return head + ":\n" + "\n".join(f"  - {m}" for m in self.messages)


# --- YAML ---------------------------------------------------------------------

_BOOL_TAG = "tag:yaml.org,2002:bool"


class _Loader(yaml.SafeLoader):
    """真偽値を true/false だけにし、同じキーの重なりを止める YAML の読み手。"""

    def construct_mapping(self, node: MappingNode, deep: bool = False) -> dict[Any, Any]:
        seen: dict[Any, Node] = {}
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            try:
                hash(key)
            except TypeError:
                continue  # 親クラスに任せる（そこでエラーになる）
            if key in seen:
                raise ConstructorError(
                    None,
                    None,
                    f"キー '{key}' が2回書かれています（{seen[key].start_mark.line + 1}行目と"
                    f"{key_node.start_mark.line + 1}行目）",
                    key_node.start_mark,
                )
            seen[key] = key_node
        return super().construct_mapping(node, deep=deep)


_Loader.yaml_implicit_resolvers = {
    first: [(tag, rx) for tag, rx in resolvers if tag != _BOOL_TAG]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
_Loader.add_implicit_resolver(
    _BOOL_TAG, re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"), list("tTfF")
)


def _construct_map(loader: _Loader, node: yaml.MappingNode) -> Any:
    """マップを作る（同じキーの確かめは _Loader.construct_mapping の中）。"""
    return loader.construct_yaml_map(node)


_Loader.add_constructor("tag:yaml.org,2002:map", _construct_map)


def _read_yaml(path: Path) -> tuple[Any, Node | None]:
    """YAML を読み、値と、行番号を引くためのノードの木を返す。"""
    if not path.is_file():
        raise ConfigError([f"ファイルが見つかりません: {path}"], path)
    # UTF-8 で読む（BOM つきも受ける）。Windows の既定の文字コードに頼らない。
    text = path.read_text(encoding="utf-8-sig")
    loader = _Loader(text)
    try:
        node = loader.get_single_node()
        data = loader.construct_document(node) if node is not None else None
    except yaml.MarkedYAMLError as e:
        mark = e.problem_mark or e.context_mark
        where = f"{mark.line + 1}行{mark.column + 1}列目: " if mark else ""
        raise ConfigError([f"{where}YAML の書き方の間違い: {e.problem or e}"], path) from e
    except yaml.YAMLError as e:
        raise ConfigError([f"YAML の書き方の間違い: {e}"], path) from e
    finally:
        loader.dispose()
    return data, node


def _line_of(node: Node | None, loc: list[Any]) -> int | None:
    """loc（パスの並び）を YAML のノードの木でたどり、いちばん深く届いた所の行番号を返す。"""
    if node is None:
        return None
    line = node.start_mark.line + 1
    for key in loc:
        child = None
        if isinstance(node, MappingNode):
            child = next((v for k, v in node.value if k.value == str(key)), None)
        elif isinstance(node, SequenceNode) and isinstance(key, int) and key < len(node.value):
            child = node.value[key]
        if child is None:
            break
        node = child
        line = node.start_mark.line + 1
    return line


# --- 型のエラーを日本語にする -------------------------------------------------

_MESSAGES = {
    "missing": "必要な項目がありません",
    "extra_forbidden": "知らない項目です（書き間違いではありませんか）",
    "float_parsing": "数値が必要です",
    "float_type": "数値が必要です",
    "int_parsing": "整数が必要です",
    "int_type": "整数が必要です",
    "int_from_float": "整数が必要です",
    "bool_parsing": "true か false が必要です",
    "bool_type": "true か false が必要です",
    "string_type": "文字列が必要です",
    "list_type": "並び（リスト）が必要です",
    "tuple_type": "並び（リスト）が必要です",
    "dict_type": "項目の組が必要です",
    "model_type": "項目の組が必要です",
    "model_attributes_type": "項目の組が必要です",
    "string_pattern_mismatch": "半角英数字と _ - で書いてください（先頭は英数字）",
    "string_too_short": "空にできません",
    "too_short": "{min_length} 個以上必要です",
    "too_long": "{max_length} 個以下にしてください",
    "greater_than": "{gt} より大きい値にしてください",
    "greater_than_equal": "{ge} 以上にしてください",
    "less_than": "{lt} より小さい値にしてください",
    "less_than_equal": "{le} 以下にしてください",
    "literal_error": "次のどれかにしてください: {expected}",
    "date_parsing": "日付（2026-12-01 の形）が必要です",
    "date_from_datetime_parsing": "日付（2026-12-01 の形）が必要です",
    "date_from_datetime_inexact": "日付（2026-12-01 の形）が必要です",
    "datetime_parsing": "日時（2026-06-21 10:00:00+09:00 の形）が必要です",
    "datetime_from_date_parsing": "日時（2026-06-21 10:00:00+09:00 の形）が必要です",
}


def _path(loc: list[Any]) -> str:
    """('building', 'facades', 2, 'along') → 'building.facades[2].along'"""
    out = ""
    for key in loc:
        if isinstance(key, int):
            out += f"[{key}]"
        else:
            out += f".{key}" if out else str(key)
    return out


def _clean_loc(loc: tuple[Any, ...]) -> list[Any]:
    parts = list(loc)
    # 値だけで書いた Sourced の値のエラーは「.value」を見せない（書いた人には見えない項目なので）
    if parts and parts[-1] == "value":
        parts.pop()
    return parts


def _short(v: Any) -> str:
    text = repr(v)
    return text if len(text) <= 40 else text[:37] + "..."


def _format_errors(err: ValidationError, root: Node | None) -> list[str]:
    lines: list[str] = []
    for e in err.errors():
        loc = _clean_loc(e["loc"])
        if e["type"] == "value_error":
            msg = str(e["ctx"]["error"]) if "ctx" in e else e["msg"]
            for raw in msg.splitlines():
                sub_loc = list(loc)
                text = raw
                if raw.startswith("@"):
                    rel, _, text = raw[1:].partition(": ")
                    sub_loc += _split_path(rel)
                lines.append(_line(sub_loc, text, root))
            continue
        template = _MESSAGES.get(e["type"])
        text = template.format(**e.get("ctx", {})) if template else e["msg"]
        if e["type"] not in ("missing", "extra_forbidden") and not isinstance(
            e.get("input"), dict | list
        ):
            text += f"（入力: {_short(e.get('input'))}）"
        lines.append(_line(loc, text, root))
    return lines


def _split_path(rel: str) -> list[Any]:
    """'facades[0].along' → ['facades', 0, 'along']"""
    out: list[Any] = []
    for part in filter(None, rel.split(".")):
        for m in re.finditer(r"([^\[\]]+)|\[(\d+)\]", part):
            out.append(m.group(1) if m.group(1) is not None else int(m.group(2)))
    return out


def _line(loc: list[Any], text: str, root: Node | None) -> str:
    path = _path(loc) or "（全体）"
    line = _line_of(root, loc)
    where = f"{path}（{line}行目）" if line else path
    return f"{where}: {text}"


def _validate[M: BaseModel](model: type[M], data: Any, root: Node | None, source: Path | None) -> M:
    if data is None:
        raise ConfigError(["中身が空です"], source)
    if not isinstance(data, dict):
        raise ConfigError(["いちばん上は「項目: 値」の組で書いてください"], source)
    try:
        return model.model_validate(data)
    except ValidationError as e:
        raise ConfigError(_format_errors(e, root), source) from e


# --- 入口 ---------------------------------------------------------------------


@dataclass(frozen=True)
class LoadedConfig:
    """読み込んだ条件ファイルと、資料一覧。"""

    path: Path
    config: Config
    documents: DocumentIndex | None
    documents_path: Path | None

    @property
    def documents_folder(self) -> Path | None:
        """資料フォルダ（書き出しで書いてはいけない所）。一覧の folder、なければ一覧のあるフォルダ。"""
        if self.documents_path is None:
            return None
        base = self.documents_path.parent
        if self.documents is not None and self.documents.folder:
            return (base / self.documents.folder).resolve()
        return base


def parse_config(data: Any) -> Config:
    """辞書から条件ファイルの型を作る。壊れていれば ConfigError。"""
    return _validate(Config, data, None, None)


def load_documents(path: Path) -> DocumentIndex:
    """資料一覧のファイルを読む。"""
    if not path.is_file():
        raise ConfigError([f"資料一覧のファイルが見つかりません: {path}"], path)
    data, root = _read_yaml(path)
    return _validate(DocumentIndex, data, root, path)


def load_config(path: str | Path) -> LoadedConfig:
    """条件ファイルを読み、資料一覧があればそれも読む。壊れていれば ConfigError。"""
    path = Path(path)
    data, root = _read_yaml(path)
    config = _validate(Config, data, root, path)
    documents = documents_path = None
    if config.documents:
        documents_path = (path.parent / config.documents).resolve()
        documents = load_documents(documents_path)
    log.info("条件ファイルを読みました: %s（%s）", path, config.name)
    return LoadedConfig(
        path=path, config=config, documents=documents, documents_path=documents_path
    )
