"""Declarative form specification model.

A FormSpec is the single source of truth for a form: the HTML template,
the PDF post-processor, and the verifier all derive from it. Field.name
is the join key across the pipeline (HTML ``name`` attribute == PDF /T).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class FieldType(StrEnum):
    TEXT = "text"
    # Rendered as a text input with a format hint; native PDF date pickers
    # are viewer-specific and not accessibility-reliable.
    DATE = "date"
    CHECKBOX = "checkbox"


@dataclass(frozen=True)
class Field:
    name: str
    label: str
    type: FieldType = FieldType.TEXT
    hint: str | None = None
    width: int = 1  # grid columns spanned, 1 or 2
    required: bool = False

    def __post_init__(self) -> None:
        if self.width not in (1, 2):
            raise ValueError(f"field {self.name!r}: width must be 1 or 2")
        if not self.name or not self.label:
            raise ValueError("field name and label must be non-empty")

    @property
    def tooltip(self) -> str:
        """Accessible name announced by screen readers (PDF /TU)."""
        parts = [self.label]
        if self.hint:
            parts.append(f"({self.hint})")
        if self.required:
            parts.append("(required)")
        return " ".join(parts)


@dataclass(frozen=True)
class Section:
    id: str
    title: str
    fields: tuple[Field, ...]


@dataclass(frozen=True)
class FormSpec:
    id: str
    title: str
    sections: tuple[Section, ...]
    lang: str = "en-US"
    intro: str | None = None

    def __post_init__(self) -> None:
        names = [f.name for f in self.all_fields()]
        dupes = {n for n in names if names.count(n) > 1}
        if dupes:
            raise ValueError(f"duplicate field names: {sorted(dupes)}")

    def all_fields(self) -> list[Field]:
        """All fields flat, in reading (and therefore tab) order."""
        return [f for section in self.sections for f in section.fields]

    def field_by_name(self) -> dict[str, Field]:
        return {f.name: f for f in self.all_fields()}
