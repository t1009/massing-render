"""資料一覧の型。

資料一覧のファイルが正本。段階1では人が手で書き、段階4の intake が同じ形式で作る。

```yaml
folder: ../資料                 # 資料フォルダ（一覧のファイルからの相対か絶対）。書かなければ一覧のある所
documents:
  - {id: A-01, title: 配置図, kind: drawing, use: shape, read: true, file: drawings/A-01.pdf}
  - {id: P-01, title: 竣工写真, kind: photo, use: reference, read: false}
```
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

#: 種類: 図面・登記・打合せの記録・写真・既存のパース・地図・そのほか
DocumentKind = Literal["drawing", "registry", "minutes", "photo", "perspective", "map", "other"]
#: 使い道: 形に使う・見せ方に使う・答え合わせ用
DocumentUse = Literal["shape", "presentation", "reference"]


class DocumentEntry(BaseModel):
    """資料一覧の1行。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    #: 図面番号など。条件ファイルの根拠（source.doc）はこの id を指す。
    id: str = Field(min_length=1)
    title: str = ""
    kind: DocumentKind
    use: DocumentUse
    #: 読んだか。読んでいない資料を根拠に書くと check で NG になる。
    read: bool
    file: str | None = None
    note: str = ""


class DocumentIndex(BaseModel):
    """資料一覧。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    #: 資料フォルダ。file はここからの相対。書かなければ一覧のファイルのあるフォルダ
    folder: str | None = None
    documents: list[DocumentEntry]

    @model_validator(mode="after")
    def _unique_ids(self) -> DocumentIndex:
        seen: dict[str, DocumentEntry] = {}
        problems = []
        for i, d in enumerate(self.documents):
            key = d.id.casefold()
            if key in seen:
                problems.append(
                    f"@documents[{i}].id: id '{d.id}' が先に書いた '{seen[key].id}' と重なっています"
                    f"（大文字小文字は区別しません）"
                )
            else:
                seen[key] = d
        if problems:
            raise ValueError("\n".join(problems))
        return self

    def get(self, doc_id: str) -> DocumentEntry | None:
        """id で引く（大文字小文字は区別しない）。なければ None。"""
        key = doc_id.casefold()
        return next((d for d in self.documents if d.id.casefold() == key), None)
