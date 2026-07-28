import pikepdf

from ada_pdf.postprocess import fix
from ada_pdf.render import group_rows
from ada_pdf.spec import Field, FieldType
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


def test_group_rows_packing():
    w1 = Field("a", "A")
    w2 = Field("b", "B", width=2)
    assert group_rows([w1, w1, w1]) == [[w1, w1], [w1]]
    assert group_rows([w2, w1, w1]) == [[w2], [w1, w1]]
    assert group_rows([w1, w2, w1]) == [[w1], [w2], [w1]]
