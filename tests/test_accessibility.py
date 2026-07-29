import pikepdf
import pytest

from ada_pdf.postprocess import fix
from ada_pdf.render import group_rows
from ada_pdf.spec import Field, FieldType, validate_values
from ada_pdf.verify import verify


def test_postprocess_uses_repurposed_structure_mode(built_pdf):
    _, report = built_pdf
    assert report.structure_mode == "repurposed"
    assert report.warnings == []


def test_all_accessibility_checks_pass(built_pdf, spec):
    pdf_path, _ = built_pdf
    report = verify(pdf_path, spec)
    failures = [c for c in report.checks if not c.passed]
    assert not failures, report.render()


def test_postprocess_is_idempotent(built_pdf, spec):
    pdf_path, _ = built_pdf
    report = fix(pdf_path, spec)
    assert report.structure_mode == "already-tagged"
    assert verify(pdf_path, spec).passed


def test_text_field_da_rewritten_to_helv(built_pdf, spec):
    pdf_path, report = built_pdf
    n_text = sum(f.type != FieldType.CHECKBOX for f in spec.all_fields())
    assert report.da_fixed == n_text
    with pikepdf.open(pdf_path) as pdf:
        acroform = pdf.Root.AcroForm
        helv = acroform.DR.Font.Helv
        assert helv.Subtype == pikepdf.Name.Type1
        assert helv.Encoding == pikepdf.Name.WinAnsiEncoding
        assert str(acroform.get("/DA", "")).endswith("/Helv 0 Tf")
        for field in acroform.Fields:
            if field.get("/FT") != pikepdf.Name.Tx:
                continue
            da = str(field.DA)
            assert "/Helv" in da and da.endswith("Tf"), f"{field.T}: {da}"


def test_prefilled_values_stored_in_v(built_prefilled_pdf, spec, sample_values):
    pdf_path, report = built_prefilled_pdf
    assert report.values_set == len(sample_values)
    with pikepdf.open(pdf_path) as pdf:
        by_name = {str(f.T): f for f in pdf.Root.AcroForm.Fields}
        for f in spec.all_fields():
            v = by_name[f.name].get("/V")
            if f.type == FieldType.CHECKBOX:
                on = v is not None and str(v) != "/Off"
                assert on == sample_values[f.name], f.name
            else:
                assert str(v) == sample_values[f.name], f.name


def test_prefilled_appearances_baked(built_prefilled_pdf, spec):
    pdf_path, report = built_prefilled_pdf
    n_text = sum(f.type != FieldType.CHECKBOX for f in spec.all_fields())
    assert report.appearances_set == n_text
    with pikepdf.open(pdf_path) as pdf:
        assert not pdf.Root.AcroForm.get("/NeedAppearances", False)
        for field in pdf.Root.AcroForm.Fields:
            if field.get("/FT") != pikepdf.Name.Tx:
                continue
            ap = field.AP.N
            assert ap.Subtype == pikepdf.Name.Form, field.T
            x0, y0, x1, y1 = (float(v) for v in field.Rect)
            bw, bh = abs(x1 - x0), abs(y1 - y0)
            bbox = [float(v) for v in ap.BBox]
            assert bbox[2] == pytest.approx(bw) and bbox[3] == pytest.approx(bh)


def test_prefilled_verifies_and_is_idempotent(built_prefilled_pdf, spec, sample_values):
    pdf_path, _ = built_prefilled_pdf
    assert verify(pdf_path, spec, values=sample_values).passed
    report = fix(pdf_path, spec, values=sample_values)
    assert report.structure_mode == "already-tagged"
    assert verify(pdf_path, spec, values=sample_values).passed


def test_flat_pdf_passes_flattened_checks(built_flat_pdf, spec, sample_values):
    pdf_path, report = built_flat_pdf
    assert report.structure_mode == "flattened"
    vreport = verify(pdf_path, spec, values=sample_values, flattened=True)
    failures = [c for c in vreport.checks if not c.passed]
    assert not failures, vreport.render()


def test_flat_pdf_has_no_form_fields(built_flat_pdf):
    pdf_path, _ = built_flat_pdf
    with pikepdf.open(pdf_path) as pdf:
        acroform = pdf.Root.get("/AcroForm")
        assert acroform is None or len(acroform.get("/Fields", [])) == 0


def test_flat_text_reads_label_then_value(built_flat_pdf, spec, sample_values):
    """Extraction order (what browser/OS read-aloud voices) must be
    section title, then label, then value, for every field in turn."""
    from pypdf import PdfReader

    pdf_path, _ = built_flat_pdf
    reader = PdfReader(str(pdf_path))
    text = "".join("".join(p.extract_text() for p in reader.pages).split())
    cursor = 0
    for section in spec.sections:
        for token in [section.title] + [
            t
            for f in section.fields
            for t in (f.label, f.display_value(sample_values[f.name]))
        ]:
            needle = "".join(token.split())
            idx = text.find(needle, cursor)
            assert idx >= 0, f"{token!r} not found after position {cursor}"
            cursor = idx + len(needle)


def test_validate_values_rejects_bad_input(spec):
    with pytest.raises(ValueError, match="unknown"):
        validate_values(spec, {"not_a_field": "x"})
    with pytest.raises(ValueError, match="checkbox"):
        validate_values(spec, {"ok_email": "yes"})
    with pytest.raises(ValueError, match="string"):
        validate_values(spec, {"first_name": True})


def test_prefilled_appearance_visibly_renders(built_prefilled_pdf, spec, sample_values):
    """Pixel proof: with NeedAppearances off, the baked appearance must
    put ink inside the first text widget's rect."""
    pdfium = pytest.importorskip("pypdfium2")

    pdf_path, _ = built_prefilled_pdf
    with pikepdf.open(pdf_path) as pdf:
        first = next(
            f for f in pdf.Root.AcroForm.Fields if f.get("/FT") == pikepdf.Name.Tx
        )
        rect = [float(v) for v in first.Rect]
        page_h = float(pdf.pages[0].MediaBox[3])

    doc = pdfium.PdfDocument(str(pdf_path))
    doc.init_forms()
    scale = 2
    img = doc[0].render(scale=scale, may_draw_forms=True).to_pil().convert("L")
    x0, x1 = sorted((rect[0], rect[2]))
    y0, y1 = sorted((rect[1], rect[3]))
    # PDF origin is bottom-left; PIL's is top-left. Inset to skip the border.
    box = img.crop((
        int(x0 * scale) + 4,
        int((page_h - y1) * scale) + 4,
        int(x1 * scale) - 4,
        int((page_h - y0) * scale) - 4,
    ))
    assert box.getextrema()[0] < 128, "no dark pixels inside the filled text widget"


def test_group_rows_packing():
    w1 = Field("a", "A")
    w2 = Field("b", "B", width=2)
    assert group_rows([w1, w1, w1]) == [[w1, w1], [w1]]
    assert group_rows([w2, w1, w1]) == [[w2], [w1, w1]]
    assert group_rows([w1, w2, w1]) == [[w1], [w2], [w1]]
