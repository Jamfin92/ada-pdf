"""Accessibility verification: assertion suite that defines "done".

Primary reader is pikepdf; pypdf acts as an independent second parser
to prove the field names/tooltips survive a different implementation.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import pikepdf
from pypdf import PdfReader

from ada_pdf.postprocess import (
    PostProcessReport,
    _cells_in_order,
    _struct_kids,
    _terminal_fields,
    _widgets_of,
)
from ada_pdf.spec import FieldType, FormSpec, Values, validate_values


@dataclass
class Check:
    name: str
    passed: bool
    detail: str = ""


@dataclass
class VerificationReport:
    checks: list[Check]

    @property
    def passed(self) -> bool:
        return all(c.passed for c in self.checks)

    def render(self) -> str:
        lines = []
        for c in self.checks:
            mark = "PASS" if c.passed else "FAIL"
            lines.append(f"[{mark}] {c.name}" + (f" — {c.detail}" if c.detail else ""))
        n_fail = sum(not c.passed for c in self.checks)
        lines.append(f"{len(self.checks) - n_fail}/{len(self.checks)} checks passed")
        return "\n".join(lines)


def verify(
    pdf_path: Path,
    spec: FormSpec,
    values: Values | None = None,
    flattened: bool = False,
) -> VerificationReport:
    checks: list[Check] = []
    pdf = pikepdf.open(pdf_path)
    expected = spec.all_fields()
    expected_names = [f.name for f in expected]
    by_name = spec.field_by_name()
    vals = validate_values(spec, values or {})

    acroform = pdf.Root.get("/AcroForm")
    terminal = (
        [t for f in acroform.Fields for t in _terminal_fields(f)] if acroform else []
    )

    if flattened:
        checks.append(Check("flattened: no form fields present", not terminal,
                            f"found {[n for n, _ in terminal]}" if terminal else ""))
        checks.extend(_check_catalog(pdf, spec))
        checks.extend(_check_metadata(pdf, spec))
        checks.append(_check_headings(pdf, spec))
        checks.extend(_check_flatten_text(pdf_path, spec, vals))
        return VerificationReport(checks)

    # --- AcroForm fields: presence, order, /TU, /FT ---
    names = [n for n, _ in terminal]
    checks.append(Check("AcroForm field names match spec in order", names == expected_names,
                        f"pdf={names}" if names != expected_names else ""))

    bad_tu, bad_ft = [], []
    for name, obj in terminal:
        f = by_name.get(name)
        if f is None:
            continue
        if str(obj.get("/TU", "")) != f.tooltip:
            bad_tu.append(name)
        want = pikepdf.Name.Btn if f.type == FieldType.CHECKBOX else pikepdf.Name.Tx
        if obj.get("/FT") != want:
            bad_ft.append(name)
    checks.append(Check("every field /TU equals spec tooltip", not bad_tu, str(bad_tu)))
    checks.append(Check("every field /FT matches spec type", not bad_ft, str(bad_ft)))

    # --- typed values must be renderable: /DA font simple + in /DR ---
    checks.append(_check_default_appearances(acroform, terminal))

    # --- pre-filled values, baked appearances ---
    if vals:
        checks.append(_check_values(terminal, by_name, vals))
    no_ap = [
        name for name, obj in terminal
        if obj.get("/FT") == pikepdf.Name.Tx
        and any("/N" not in (w.get("/AP") or {}) for w in _widgets_of(obj))
    ]
    checks.append(Check("every text widget has a baked /AP /N", not no_ap, str(no_ap)))
    checks.append(Check(
        "NeedAppearances off (appearances are baked)",
        acroform is None or not acroform.get("/NeedAppearances", False),
    ))

    # --- widget geometry and page annot order ---
    annot_names, bad_rect = [], []
    for page in pdf.pages:
        media = [float(x) for x in page.MediaBox]
        for a in page.get("/Annots", []):
            if a.get("/Subtype") != pikepdf.Name.Widget:
                continue
            annot_names.append(str(a.get("/T", "")))
            # /Rect corner order is not guaranteed; normalize before checking.
            raw = [float(x) for x in a.Rect]
            x0, x1 = sorted((raw[0], raw[2]))
            y0, y1 = sorted((raw[1], raw[3]))
            inside = (
                x0 < x1 and y0 < y1
                and media[0] <= x0 and x1 <= media[2]
                and media[1] <= y0 and y1 <= media[3]
            )
            if not inside:
                bad_rect.append(str(a.get("/T", "")))
    checks.append(Check("page Annots follow spec order", annot_names == expected_names,
                        f"pdf={annot_names}" if annot_names != expected_names else ""))
    checks.append(Check("widget rects non-degenerate and on-page", not bad_rect, str(bad_rect)))

    checks.extend(_check_catalog(pdf, spec))
    checks.extend(_check_metadata(pdf, spec))

    # --- structure tree: every widget reachable via a /Form OBJR ---
    checks.extend(_check_structure(pdf, terminal, expected_names))
    checks.append(_check_headings(pdf, spec))
    checks.append(_check_label_before_field(pdf, spec))

    # --- pypdf cross-check + rendered text sanity ---
    checks.extend(_check_with_pypdf(pdf_path, spec))

    return VerificationReport(checks)


def _check_catalog(pdf: pikepdf.Pdf, spec: FormSpec) -> list[Check]:
    checks = [Check("/Lang set", str(pdf.Root.get("/Lang", "")) == spec.lang)]
    mi = pdf.Root.get("/MarkInfo")
    checks.append(Check("/MarkInfo Marked true", bool(mi is not None and mi.get("/Marked"))))
    vp = pdf.Root.get("/ViewerPreferences")
    checks.append(Check("DisplayDocTitle true", bool(vp is not None and vp.get("/DisplayDocTitle"))))
    checks.append(Check("StructTreeRoot present", "/StructTreeRoot" in pdf.Root))
    checks.append(Check("every page /Tabs /S",
                        all(p.obj.get("/Tabs") == pikepdf.Name.S for p in pdf.pages)))
    return checks


def _check_metadata(pdf: pikepdf.Pdf, spec: FormSpec) -> list[Check]:
    checks = []
    with pdf.open_metadata() as meta:
        checks.append(Check("XMP dc:title matches", meta.get("dc:title") == spec.title,
                            str(meta.get("dc:title"))))
        checks.append(Check("XMP pdfuaid:part == 1", meta.get("pdfuaid:part") == "1"))
    checks.append(Check("DocInfo /Title matches",
                        str(pdf.docinfo.get("/Title", "")) == spec.title))
    return checks


_DA_FONT_RE = re.compile(r"/([^\s/]+)\s+[\d.]+\s+Tf\b")


def _check_default_appearances(acroform, terminal) -> Check:
    """Text-field /DA must name a non-Type0 font present in AcroForm /DR.

    An Identity-H (Type0) /DA font means viewers cannot build appearance
    streams for typed values: they render blank and screen readers only
    announce the label.
    """
    dr = acroform.get("/DR") if acroform is not None else None
    dr_fonts = dr.get("/Font") if dr is not None else None
    bad = []
    for name, obj in terminal:
        if obj.get("/FT") != pikepdf.Name.Tx:
            continue
        m = _DA_FONT_RE.search(str(obj.get("/DA", "")))
        font = (
            dr_fonts.get(pikepdf.Name(f"/{m.group(1)}"))
            if m and dr_fonts is not None
            else None
        )
        if font is None or font.get("/Subtype") == pikepdf.Name.Type0:
            bad.append(name)
    return Check("text-field /DA uses a simple font from /DR", not bad, str(bad))


def _check_structure(pdf, terminal, expected_names) -> list[Check]:
    checks = []
    sr = pdf.Root.get("/StructTreeRoot")
    form_elems: list[pikepdf.Object] = []  # document order
    if sr is not None and "/K" in sr:
        roots = list(sr.K) if isinstance(sr.K, pikepdf.Array) else [sr.K]
        stack = roots[::-1]
        while stack:
            el = stack.pop()
            if el.get("/S") == pikepdf.Name.Form:
                form_elems.append(el)
            stack.extend(_struct_kids(el)[::-1])

    widget_by_objgen = {}
    for name, obj in terminal:
        for w in _widgets_of(obj):
            widget_by_objgen[w.objgen] = name

    linked_order, missing_backlink = [], []
    nums = sr.ParentTree.Nums if (sr is not None and "/ParentTree" in sr) else pikepdf.Array()
    parent_tree = {int(nums[i]): nums[i + 1] for i in range(0, len(nums), 2)}
    for el in form_elems:
        k = el.get("/K")
        items = (list(k) if isinstance(k, pikepdf.Array) else [k]) if k is not None else []
        for i in items:
            if isinstance(i, pikepdf.Dictionary) and i.get("/Type") == pikepdf.Name.OBJR:
                w = i.Obj
                name = widget_by_objgen.get(w.objgen)
                if name:
                    linked_order.append(name)
                sp = w.get("/StructParent")
                back = parent_tree.get(int(sp)) if sp is not None else None
                if back is None or back.objgen != el.objgen:
                    missing_backlink.append(name or str(w.objgen))
    checks.append(Check("all widgets linked as /Form elements, in reading order",
                        linked_order == expected_names,
                        f"linked={linked_order}" if linked_order != expected_names else ""))
    checks.append(Check("ParentTree back-links resolve to Form elements",
                        not missing_backlink, str(missing_backlink)))
    return checks


def _check_values(terminal, by_name, vals) -> Check:
    """Every supplied value must be stored in the field's /V."""
    bad = []
    for name, obj in terminal:
        f = by_name.get(name)
        if f is None or name not in vals:
            continue
        want = vals[name]
        v = obj.get("/V")
        if f.type == FieldType.CHECKBOX:
            on = v is not None and str(v) not in ("/Off", "")
            if on != want:
                bad.append(f"{name}={v}")
        elif str(v or "") != want:
            bad.append(f"{name}={v!r}")
    return Check("field /V matches supplied values", not bad, str(bad))


def _struct_root_kids(pdf: pikepdf.Pdf) -> list[pikepdf.Object]:
    sr = pdf.Root.get("/StructTreeRoot")
    if sr is None or "/K" not in sr:
        return []
    return list(sr.K) if isinstance(sr.K, pikepdf.Array) else [sr.K]


def _check_headings(pdf: pikepdf.Pdf, spec: FormSpec) -> Check:
    """Structure tree must read H1 (title) then one H2 per section."""
    seq = []
    stack = _struct_root_kids(pdf)[::-1]
    while stack:
        el = stack.pop()
        s = el.get("/S")
        if s in (pikepdf.Name.H1, pikepdf.Name.H2):
            seq.append(str(s))
        stack.extend(_struct_kids(el)[::-1])
    want = ["/H1"] + ["/H2"] * len(spec.sections)
    return Check("headings: H1 then one H2 per section", seq == want, f"found {seq}")


def _elem_has_direct_text(el: pikepdf.Object) -> bool:
    """True if the element's /K holds marked content (an MCID or MCR)."""
    k = el.get("/K")
    if k is None:
        return False
    items = list(k) if isinstance(k, pikepdf.Array) else [k]
    for i in items:
        if isinstance(i, pikepdf.Dictionary):
            if i.get("/Type") == pikepdf.Name.MCR:
                return True
            continue
        try:
            int(i)  # a bare MCID
            return True
        except (TypeError, ValueError):
            continue
    return False


def _check_label_before_field(pdf: pikepdf.Pdf, spec: FormSpec) -> Check:
    """Within each cell, label text must precede the /Form element.

    This is the tag-order guarantee behind "read the label, then the
    field" — /Tabs /S makes announce order follow structure order.
    """
    cells = _cells_in_order(_struct_root_kids(pdf), spec, PostProcessReport())
    if cells is None:
        return Check("label precedes field in structure order", False,
                     "structure tree shape does not match spec")
    bad = []
    for f, cell in zip(spec.all_fields(), cells):
        events = []

        def walk(el):
            if el.get("/S") == pikepdf.Name.Form:
                events.append("form")
                return
            if _elem_has_direct_text(el):
                events.append("text")
            for kid in _struct_kids(el):
                walk(kid)

        walk(cell)
        if "form" not in events or "text" not in events[: events.index("form")]:
            bad.append(f.name)
    return Check("label precedes field in structure order", not bad, str(bad))


def _stripped_text(pdf_path: Path) -> str:
    reader = PdfReader(str(pdf_path))
    return "".join("".join(page.extract_text() for page in reader.pages).split())


def _check_flatten_text(pdf_path: Path, spec: FormSpec, vals) -> list[Check]:
    """Sequential-order proof for read-aloud: title, then per field label
    then value, each strictly after the previous match in extracted text.

    Extraction order is what browser/OS read-aloud tools voice, so this
    is the machine check of "labels then their values, sequentially".
    """
    text = _stripped_text(pdf_path)
    problems = []
    cursor = 0
    for section in spec.sections:
        tokens = [("section title", section.title)]
        for f in section.fields:
            tokens.append((f"label {f.name}", f.label))
            if f.name in vals:
                tokens.append((f"value {f.name}", f.display_value(vals[f.name])))
        for what, token in tokens:
            needle = "".join(str(token).split())
            if not needle:
                continue
            idx = text.find(needle, cursor)
            if idx < 0:
                problems.append(f"{what} ({token!r}) not found after position {cursor}")
            else:
                cursor = idx + len(needle)
    return [Check("flattened text reads title, label, value in order",
                  not problems, "; ".join(problems))]


def _check_with_pypdf(pdf_path: Path, spec: FormSpec) -> list[Check]:
    checks = []
    reader = PdfReader(str(pdf_path))
    fields = reader.get_fields() or {}
    missing = [f.name for f in spec.all_fields() if f.name not in fields]
    checks.append(Check("pypdf cross-check: all fields visible", not missing, str(missing)))
    bad_tu = [
        f.name for f in spec.all_fields()
        if f.name in fields and fields[f.name].get("/TU") != f.tooltip
    ]
    checks.append(Check("pypdf cross-check: tooltips match", not bad_tu, str(bad_tu)))

    # pypdf may break lines mid-label; compare with all whitespace stripped.
    text = "".join("".join(page.extract_text() for page in reader.pages).split())
    missing_text = [s.title for s in spec.sections if "".join(s.title.split()) not in text]
    missing_text += [f.label for f in spec.all_fields() if "".join(f.label.split()) not in text]
    checks.append(Check("all section titles and labels rendered as text",
                        not missing_text, str(missing_text)))
    return checks


def dump(pdf_path: Path) -> str:
    """Human-readable inventory: field table + structure-tree summary."""
    pdf = pikepdf.open(pdf_path)
    lines = ["name | FT | TU | page | rect | tab-index"]
    idx = 0
    for pno, page in enumerate(pdf.pages):
        for a in page.get("/Annots", []):
            if a.get("/Subtype") != pikepdf.Name.Widget:
                continue
            rect = ",".join(f"{float(x):.0f}" for x in a.Rect)
            lines.append(
                f"{a.get('/T')} | {a.get('/FT')} | {a.get('/TU')} | {pno + 1} | {rect} | {idx}"
            )
            idx += 1

    lines.append("")
    lines.append("structure tree (first 4 levels):")
    sr = pdf.Root.get("/StructTreeRoot")

    def walk(el, depth):
        if depth > 4 or not isinstance(el, pikepdf.Dictionary):
            return
        lines.append("  " * depth + str(el.get("/S", "?")))
        for kid in _struct_kids(el):
            walk(kid, depth + 1)

    if sr is not None and "/K" in sr:
        roots = list(sr.K) if isinstance(sr.K, pikepdf.Array) else [sr.K]
        for r in roots:
            walk(r, 0)
    return "\n".join(lines)
