"""Declarative form specification model.

A FormSpec is the single source of truth for a form: the HTML template,
the PDF post-processor, and the verifier all derive from it. Field.name
is the join key across the pipeline (HTML ``name`` attribute == PDF /T).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

# Per-instance fill data: field name -> typed text (TEXT/DATE) or bool (CHECKBOX).
Values = Mapping[str, str | bool]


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

    def display_value(self, value: str | bool) -> str:
        """Read-aloud text for a filled value ("Yes"/"No" for checkboxes)."""
        if self.type == FieldType.CHECKBOX:
            return "Yes" if value else "No"
        return str(value)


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


def validate_values(spec: FormSpec, values: Mapping[str, object]) -> dict[str, str | bool]:
    """Check a fill mapping against the spec; returns a normalized dict.

    Checkboxes take bools, everything else takes strings. Unknown field
    names are an error rather than being silently dropped.
    """
    by_name = spec.field_by_name()
    unknown = sorted(set(values) - set(by_name))
    if unknown:
        raise ValueError(f"values for unknown fields: {unknown}")
    normalized: dict[str, str | bool] = {}
    for name, value in values.items():
        f = by_name[name]
        if f.type == FieldType.CHECKBOX:
            if not isinstance(value, bool):
                raise ValueError(f"field {name!r} is a checkbox; value must be a bool")
        elif not isinstance(value, str):
            raise ValueError(f"field {name!r} takes a string value")
        normalized[name] = value
    return normalized
