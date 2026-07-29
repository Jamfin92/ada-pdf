"""pikepdf accessibility fixer.

WeasyPrint 69 produces a tagged PDF with fillable fields, but (see
WeasyPrint issue #2726) it does not set /TU tooltips — the accessible
name screen readers announce — and does not link widget annotations
into the structure tree. This module closes those gaps:

1. /TU on every field, from the spec's label/hint/required text.
2. Widgets linked into the structure tree as /Form elements, in
   reading order, with OBJR references and ParentTree back-links.
3. Catalog/viewer metadata: /Lang, /MarkInfo, DisplayDocTitle,
   page /Tabs /S, DocInfo /Title.
4. Text-field /DA rewritten to a standard /Helv Type1 font.
   WeasyPrint's /DA points at the page's subset-embedded Identity-H
   font, which viewers cannot encode typed values with — the value
   renders blank and screen readers in browse mode read only labels.
5. /AP /N appearance streams baked for text fields from their /V
   (pre-filled values), with NeedAppearances off, so values render in
   every viewer rather than only ones that regenerate appearances.

Every step is idempotent, so re-running (or upgrading to a WeasyPrint
that fixes #2726 natively) is harmless. Flattened builds (values as
plain text content, no form fields) only get the catalog/metadata steps.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field as dc_field
from pathlib import Path

import pikepdf

from ada_pdf.spec import FieldType, FormSpec, Values, validate_values


@dataclass
class PostProcessReport:
    tooltips_set: int = 0
    da_fixed: int = 0
    values_set: int = 0
    appearances_set: int = 0
    structure_mode: str = "skipped"  # "repurposed" | "appended" | "already-tagged" | "flattened"
    warnings: list[str] = dc_field(default_factory=list)


class PostProcessError(RuntimeError):
    pass


def _terminal_fields(node: pikepdf.Object, prefix: str = "") -> list[tuple[str, pikepdf.Object]]:
    """Yield (fully-qualified name, field object) for terminal fields."""
    out = []
    name = str(node.T) if "/T" in node else None
    full = f"{prefix}.{name}" if prefix and name else (name or prefix)
    kids = node.get("/Kids")
    if kids is not None and any("/T" in k for k in kids):
        for k in kids:
            out.extend(_terminal_fields(k, full))
    else:
        out.append((full, node))
    return out


def _widgets_of(field_obj: pikepdf.Object) -> list[pikepdf.Object]:
    kids = field_obj.get("/Kids")
    if kids is not None:
        return [k for k in kids if k.get("/Subtype") == pikepdf.Name.Widget]
    return [field_obj]  # merged field/widget dictionary


def _struct_kids(el: pikepdf.Object) -> list[pikepdf.Object]:
    """Structure-element children of a StructElem (skip MCIDs/OBJRs)."""
    k = el.get("/K")
    if k is None:
        return []
    items = list(k) if isinstance(k, pikepdf.Array) else [k]
    return [
        i for i in items
        if isinstance(i, pikepdf.Dictionary) and i.get("/Type") != pikepdf.Name.OBJR and "/S" in i
    ]


def _has_any_kids(el: pikepdf.Object) -> bool:
    k = el.get("/K")
    if k is None:
        return False
    return len(k) > 0 if isinstance(k, pikepdf.Array) else True


def _already_tagged(root_kids: list[pikepdf.Object]) -> bool:
    stack = list(root_kids)
    while stack:
        el = stack.pop()
        if el.get("/S") == pikepdf.Name.Form:
            k = el.get("/K")
            items = (list(k) if isinstance(k, pikepdf.Array) else [k]) if k is not None else []
            for i in items:
                if isinstance(i, pikepdf.Dictionary) and i.get("/Type") == pikepdf.Name.OBJR:
                    return True
        stack.extend(_struct_kids(el))
    return False


def fix(
    pdf_path: Path,
    spec: FormSpec,
    flattened: bool = False,
    values: Values | None = None,
) -> PostProcessReport:
    report = PostProcessReport()
    with pikepdf.open(pdf_path, allow_overwriting_input=True) as pdf:
        if flattened:
            # Flattened variant has no form fields; values are plain tagged
            # text content, so only catalog/metadata steps apply.
            report.structure_mode = "flattened"
            _set_catalog(pdf, spec)
            _set_tabs(pdf)
            _set_doc_info(pdf, spec, report)
            pdf.save(pdf_path)
            return report
        field_map = _build_field_map(pdf, spec)
        _set_tooltips(field_map, spec, report)
        _set_values(field_map, spec, values or {}, report)
        _fix_default_appearances(pdf, field_map, report)
        _generate_text_appearances(pdf, field_map, report)
        _set_catalog(pdf, spec)
        _set_tabs(pdf)
        _set_doc_info(pdf, spec, report)
        _link_structure(pdf, field_map, spec, report)
        _check_field_order(pdf, spec, report)
        pdf.save(pdf_path)
    return report


def _build_field_map(
    pdf: pikepdf.Pdf, spec: FormSpec
) -> dict[str, tuple[pikepdf.Object, list[pikepdf.Object]]]:
    acroform = pdf.Root.get("/AcroForm")
    if acroform is None or "/Fields" not in acroform:
        raise PostProcessError("PDF has no AcroForm — was it rendered with pdf_forms=True?")
    found: dict[str, tuple[pikepdf.Object, list[pikepdf.Object]]] = {}
    for name, obj in [t for f in acroform.Fields for t in _terminal_fields(f)]:
        found[name] = (obj, _widgets_of(obj))
    missing = [f.name for f in spec.all_fields() if f.name not in found]
    if missing:
        raise PostProcessError(f"spec fields missing from PDF AcroForm: {missing}")
    return found


def _set_tooltips(field_map, spec: FormSpec, report: PostProcessReport) -> None:
    for spec_field in spec.all_fields():
        obj, _ = field_map[spec_field.name]
        obj.TU = pikepdf.String(spec_field.tooltip)
        report.tooltips_set += 1


def _checkbox_on_state(widget: pikepdf.Object) -> pikepdf.Name:
    """The widget's non-Off appearance state name (WeasyPrint uses /on)."""
    ap = widget.get("/AP")
    normal = ap.get("/N") if ap is not None else None
    if normal is not None:
        for key in normal.keys():
            if key != "/Off":
                return pikepdf.Name(key)
    return pikepdf.Name("/on")


def _set_values(field_map, spec: FormSpec, values: Values, report) -> None:
    """Write pre-fill values into /V (and /AS for checkboxes).

    Text values are not passed through the HTML: WeasyPrint would tag a
    phantom empty span for them inside the input's placeholder element,
    which breaks reading-order repurposing. Checkbox checked-ness *is*
    set in the HTML so WeasyPrint authors the right appearance state;
    this re-asserts /V so a values-only rebuild is still correct.
    """
    values = validate_values(spec, values)
    for spec_field in spec.all_fields():
        if spec_field.name not in values:
            continue
        obj, widgets = field_map[spec_field.name]
        value = values[spec_field.name]
        if spec_field.type == FieldType.CHECKBOX:
            state = _checkbox_on_state(widgets[0]) if value else pikepdf.Name.Off
            obj.V = state
            for w in widgets:
                w.AS = state
        else:
            obj.V = pikepdf.String(str(value))
        report.values_set += 1


_DA_SIZE_RE = re.compile(r"([\d.]+)\s+Tf\b")
_DA_COLOR_RE = re.compile(r"((?:[\d.]+\s+){1,4})(rg|g|k)\b")


def _fix_default_appearances(pdf, field_map, report: PostProcessReport) -> None:
    """Point text-field /DA at a non-subset WinAnsi /Helv, keeping size/color.

    Identity-H fonts map 2-byte glyph IDs, so a viewer regenerating the
    appearance for a typed value (NeedAppearances) produces blank glyphs.
    """
    acroform = pdf.Root.AcroForm
    if "/DR" not in acroform:
        acroform.DR = pikepdf.Dictionary()
    if "/Font" not in acroform.DR:
        acroform.DR.Font = pikepdf.Dictionary()
    if "/Helv" not in acroform.DR.Font:
        acroform.DR.Font.Helv = pdf.make_indirect(
            pikepdf.Dictionary(
                Type=pikepdf.Name.Font,
                Subtype=pikepdf.Name.Type1,
                BaseFont=pikepdf.Name.Helvetica,
                Encoding=pikepdf.Name.WinAnsiEncoding,
            )
        )
    acroform.DA = pikepdf.String("0 g /Helv 0 Tf")
    # Appearance streams are baked by _generate_text_appearances, so the
    # viewer is not asked to regenerate them on open (strict readers and
    # print paths ignore NeedAppearances; a baked /AP works everywhere).
    acroform.NeedAppearances = False
    for obj, _ in field_map.values():
        if obj.get("/FT") not in (pikepdf.Name.Tx, pikepdf.Name.Ch):
            continue
        old = str(obj.get("/DA", ""))
        size = m.group(1) if (m := _DA_SIZE_RE.search(old)) else "0"
        colors = _DA_COLOR_RE.findall(old)
        color = f"{colors[-1][0].strip()} {colors[-1][1]}" if colors else "0 g"
        obj.DA = pikepdf.String(f"{color} /Helv {size} Tf")
        report.da_fixed += 1


def _escape_pdf_string(data: bytes) -> bytes:
    return data.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def _generate_text_appearances(pdf, field_map, report: PostProcessReport) -> None:
    """Bake /AP /N appearance streams for text fields from their /V.

    WeasyPrint sets /V from the input's value attribute but authors no
    appearance, so the typed value is invisible in viewers that don't
    honor NeedAppearances (print pipelines, strict readers). Baking the
    appearance makes the value part of the file. Runs for every text
    field (empty /V included) so the pass is deterministic and idempotent.
    """
    helv = pdf.Root.AcroForm.DR.Font.Helv
    for name, (obj, widgets) in field_map.items():
        if obj.get("/FT") != pikepdf.Name.Tx:
            continue
        value = str(obj.get("/V", ""))
        try:
            encoded = value.encode("cp1252")
        except UnicodeEncodeError:
            report.warnings.append(
                f"field {name}: value not WinAnsi-encodable; characters replaced"
            )
            encoded = value.encode("cp1252", errors="replace")
        da = str(obj.get("/DA", ""))
        size = float(m.group(1)) if (m := _DA_SIZE_RE.search(da)) else 0.0
        colors = _DA_COLOR_RE.findall(da)
        color = f"{colors[-1][0].strip()} {colors[-1][1]}" if colors else "0 g"
        for w in widgets:
            raw = [float(x) for x in w.Rect]
            x0, x1 = sorted((raw[0], raw[2]))
            y0, y1 = sorted((raw[1], raw[3]))
            width, height = x1 - x0, y1 - y0
            fs = size if size > 0 else min(height - 4, 10.5)
            if fs <= 0:
                fs = 10.5
            # Vertically center the baseline, allowing for Helvetica's
            # ~0.21em descender; clamp so tiny rects still show text.
            ty = max((height - fs) / 2 + 0.21 * fs, 1.0)
            content = (
                b"/Tx BMC\nq\nBT\n"
                + f"{color} /Helv {fs:g} Tf\n2 {ty:.2f} Td\n".encode("ascii")
                + b"(" + _escape_pdf_string(encoded) + b") Tj\n"
                + b"ET\nQ\nEMC\n"
            )
            stream = pikepdf.Stream(pdf, content)
            stream.Type = pikepdf.Name.XObject
            stream.Subtype = pikepdf.Name.Form
            stream.BBox = pikepdf.Array([0, 0, width, height])
            stream.Resources = pikepdf.Dictionary(
                Font=pikepdf.Dictionary(Helv=helv)
            )
            w.AP = pikepdf.Dictionary(N=stream)
            report.appearances_set += 1


def _set_catalog(pdf: pikepdf.Pdf, spec: FormSpec) -> None:
    pdf.Root.Lang = pikepdf.String(spec.lang)
    if "/MarkInfo" not in pdf.Root:
        pdf.Root.MarkInfo = pikepdf.Dictionary()
    pdf.Root.MarkInfo.Marked = True
    if "/ViewerPreferences" not in pdf.Root:
        pdf.Root.ViewerPreferences = pikepdf.Dictionary()
    pdf.Root.ViewerPreferences.DisplayDocTitle = True


def _set_tabs(pdf: pikepdf.Pdf) -> None:
    for page in pdf.pages:
        page.obj.Tabs = pikepdf.Name.S


def _set_doc_info(pdf: pikepdf.Pdf, spec: FormSpec, report: PostProcessReport) -> None:
    with pdf.open_metadata(set_pikepdf_as_editor=False, update_docinfo=False) as meta:
        meta["dc:title"] = spec.title
        if meta.get("pdfuaid:part") != "1":
            report.warnings.append("XMP pdfuaid:part is not '1' after metadata edit")
    pdf.docinfo["/Title"] = pikepdf.String(spec.title)


def _link_structure(pdf, field_map, spec: FormSpec, report: PostProcessReport) -> None:
    """Turn each input's placeholder StructElem into a /Form element.

    WeasyPrint emits an empty NonStruct element exactly where each
    <input> sits in the DOM (after its label, inside the grid cell), so
    repurposing it puts the field in the correct reading-order position.
    Template shape relied on (verified by _cells_in_order, degraded
    fallback otherwise): Document -> Sect(section) -> [H2], Div(row)*
    -> Div(cell) [-> Div(check-row)] -> NonStruct(label), NonStruct(empty input).
    """
    struct_root = pdf.Root.get("/StructTreeRoot")
    if struct_root is None:
        raise PostProcessError("PDF has no StructTreeRoot — tagging failed at render time")
    root_kids = _struct_kids_of_root(struct_root)
    if _already_tagged(root_kids):
        report.structure_mode = "already-tagged"
        return

    next_key = _next_parent_tree_key(pdf, struct_root)
    nums = struct_root.ParentTree.Nums

    cells = _cells_in_order(root_kids, spec, report)
    spec_fields = spec.all_fields()
    if cells is not None:
        report.structure_mode = "repurposed"
        for spec_field, cell in zip(spec_fields, cells):
            placeholder = _input_placeholder(cell)
            if placeholder is None:
                report.warnings.append(
                    f"no input placeholder element found for {spec_field.name}; appending to cell"
                )
                placeholder = _append_child_elem(pdf, cell)
            _make_form_elem(pdf, placeholder, field_map[spec_field.name], next_key, nums)
            next_key += 1
    else:
        # Degraded mode: append Form elements in spec order under Document.
        # Announce/tab order stays correct via /TU, /Tabs /S and Annots order.
        report.structure_mode = "appended"
        document = root_kids[0]
        for spec_field in spec_fields:
            elem = _append_child_elem(pdf, document)
            _make_form_elem(pdf, elem, field_map[spec_field.name], next_key, nums)
            next_key += 1

    struct_root.ParentTreeNextKey = next_key


def _struct_kids_of_root(struct_root: pikepdf.Object) -> list[pikepdf.Object]:
    k = struct_root.get("/K")
    if k is None:
        return []
    return list(k) if isinstance(k, pikepdf.Array) else [k]


def _next_parent_tree_key(pdf: pikepdf.Pdf, struct_root: pikepdf.Object) -> int:
    if "/ParentTree" not in struct_root:
        struct_root.ParentTree = pdf.make_indirect(pikepdf.Dictionary(Nums=pikepdf.Array()))
    nums = struct_root.ParentTree.Nums
    existing = [int(nums[i]) for i in range(0, len(nums), 2)]
    declared = struct_root.get("/ParentTreeNextKey")
    return max([int(declared) if declared is not None else 0, *[k + 1 for k in existing]], default=0)


def _cells_in_order(root_kids, spec: FormSpec, report: PostProcessReport):
    """Locate each field's cell Div in document order, or None on mismatch."""
    if not root_kids:
        return None
    document = root_kids[0]
    fieldsets = [
        el for el in _struct_kids(document) if el.get("/S") == pikepdf.Name.Sect
    ]
    if len(fieldsets) != len(spec.sections):
        report.warnings.append(
            f"expected {len(spec.sections)} section elements, found {len(fieldsets)}"
        )
        return None
    cells = []
    for section, fs in zip(spec.sections, fieldsets):
        rows = [el for el in _struct_kids(fs) if el.get("/S") == pikepdf.Name.Div]
        section_cells = [
            cell
            for row in rows
            for cell in _struct_kids(row)
            if cell.get("/S") == pikepdf.Name.Div
        ]
        if len(section_cells) != len(section.fields):
            report.warnings.append(
                f"section {section.id}: expected {len(section.fields)} cells, "
                f"found {len(section_cells)}"
            )
            return None
        cells.extend(section_cells)
    return cells


def _input_placeholder(cell: pikepdf.Object) -> pikepdf.Object | None:
    """The empty NonStruct WeasyPrint emitted for the <input> in this cell."""
    stack = [cell]
    while stack:
        el = stack.pop(0)
        for kid in _struct_kids(el):
            if kid.get("/S") == pikepdf.Name.NonStruct and not _has_any_kids(kid):
                return kid
            stack.append(kid)
    return None


def _append_child_elem(pdf: pikepdf.Pdf, parent: pikepdf.Object) -> pikepdf.Object:
    elem = pdf.make_indirect(
        pikepdf.Dictionary(
            Type=pikepdf.Name.StructElem, S=pikepdf.Name.NonStruct, P=parent
        )
    )
    if "/K" not in parent:
        parent.K = pikepdf.Array()
    elif not isinstance(parent.K, pikepdf.Array):
        parent.K = pikepdf.Array([parent.K])
    parent.K.append(elem)
    return elem


def _make_form_elem(pdf, elem, mapped, key: int, nums: pikepdf.Object) -> None:
    """Repurpose ``elem`` as a /Form element referencing the field's widget."""
    _, widgets = mapped
    widget = widgets[0]
    page = widget.P
    elem.S = pikepdf.Name.Form
    elem.Pg = page
    elem.K = pikepdf.Array(
        [pikepdf.Dictionary(Type=pikepdf.Name.OBJR, Obj=widget, Pg=page)]
    )
    widget.StructParent = key
    nums.append(key)
    nums.append(elem)


def _check_field_order(pdf: pikepdf.Pdf, spec: FormSpec, report: PostProcessReport) -> None:
    """Ensure AcroForm.Fields and page Annots follow spec (reading) order."""
    expected = [f.name for f in spec.all_fields()]
    acro_names = [
        name for f in pdf.Root.AcroForm.Fields for name, _ in _terminal_fields(f)
    ]
    if acro_names != expected:
        order = {n: i for i, n in enumerate(expected)}
        fields = sorted(
            pdf.Root.AcroForm.Fields,
            key=lambda f: min(order.get(n, len(order)) for n, _ in _terminal_fields(f)),
        )
        pdf.Root.AcroForm.Fields = pikepdf.Array(fields)
        report.warnings.append("reordered AcroForm.Fields to spec order")
    for page in pdf.pages:
        annots = page.get("/Annots")
        if annots is None:
            continue
        widgets = [a for a in annots if a.get("/Subtype") == pikepdf.Name.Widget]
        names = [str(a.get("/T", "")) for a in widgets]
        in_spec = [n for n in names if n in expected]
        if in_spec != sorted(in_spec, key=lambda n: expected.index(n)):
            order = {n: i for i, n in enumerate(expected)}
            others = [a for a in annots if a.get("/Subtype") != pikepdf.Name.Widget]
            widgets.sort(key=lambda a: order.get(str(a.get("/T", "")), len(order)))
            page.obj.Annots = pikepdf.Array(others + widgets)
            report.warnings.append("reordered page Annots to spec order")
