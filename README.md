# ada-pdf

A harness for generating **ADA-compliant, tagged, fillable PDF forms** whose
labels and fields are announced in the correct order by screen readers and
read-aloud features in Adobe Acrobat, Microsoft Edge, and Firefox.

Forms are defined as declarative Python specs, rendered to semantic HTML/CSS,
converted to a tagged PDF (PDF/UA-1 variant) by WeasyPrint, then repaired by a
pikepdf post-processor and checked by an automated verifier.

## Why the post-processor?

WeasyPrint 69 produces tagged PDFs with fillable AcroForm fields, but (see
[WeasyPrint #2726](https://github.com/Kozea/WeasyPrint/issues/2726)) it does
not set `/TU` tooltips — the accessible name screen readers announce — and does
not link widget annotations into the logical structure tree. The post-processor
closes those gaps:

- `/TU` tooltip on every field, derived from the field's label, hint, and
  required flag (single source of truth in the spec).
- Each widget linked into the structure tree as a `/Form` element with an
  `OBJR` reference, **in reading-order position** (the empty structure element
  WeasyPrint emits for each `<input>` is repurposed in place), plus ParentTree
  back-links.
- Catalog and viewer metadata: `/Lang`, `/MarkInfo`, `DisplayDocTitle`,
  page `/Tabs /S` (structure tab order), XMP + DocInfo title.

Every step is idempotent: when a WeasyPrint release fixes #2726 natively, the
post-processor detects the existing tagging and leaves it alone.

## Setup

System packages (Debian/Ubuntu): `libpango-1.0-0 libpangoft2-1.0-0 fonts-dejavu-core`

```sh
python3 -m venv .venv            # or: uv venv .venv
.venv/bin/pip install -e '.[dev]'
```

## Usage

```sh
# render + post-process + verify (non-zero exit if any check fails)
python -m ada_pdf build user_information

# re-verify an existing PDF; --dump prints the field/tab-order table
# and a structure-tree summary
python -m ada_pdf verify output/user_information.pdf --spec user_information --dump

# list available form specs
python -m ada_pdf list

# debug layout: also write the intermediate HTML
python -m ada_pdf build user_information --keep-html
```

## Adding a form

1. Create `src/ada_pdf/specs/<your_form>.py` with a `FormSpec` (see
   `user_information.py`): sections of `Field(name, label, type, hint, width,
   required)`. `width=2` spans the full row; otherwise fields pair up two per
   row, left-justified.
2. Register it in `src/ada_pdf/specs/__init__.py`.
3. `python -m ada_pdf build <your_form>` — the build fails unless every
   accessibility check passes.

## Automated checks

`verify` asserts, among other things: field names/order match the spec in both
`AcroForm.Fields` and page `Annots`; every field's `/TU` equals its spec
tooltip; widget rectangles are on-page; `/Lang`, `/MarkInfo`,
`DisplayDocTitle`, `/Tabs /S`, and titles are set; every widget is reachable
via a `/Form` structure element in reading order with valid ParentTree
back-links; and a second, independent parser (pypdf) sees the same fields and
tooltips. Run `pytest` for the same checks as a test suite.

## Manual screen-reader checklist

- **Adobe Acrobat (Windows):** title bar shows "User Information Form", not
  the filename. View ▸ Read Out Loud ▸ Read This Page: hears the heading, each
  section title, then label/field pairs in section order. Tab moves through
  fields in visual order; hovering a field shows its tooltip.
- **NVDA + Edge:** browse mode (arrow keys) announces section names, labels,
  then "edit" fields with their accessible names; no "unlabeled edit"
  anywhere. Tab in focus mode announces each field's name.
- **Firefox (pdf.js):** fields are fillable; Tab order matches visual order;
  with NVDA, each field announces its label.

## Known limitations (v1)

- Checkbox glyphs use non-embedded ZapfDingbats (WeasyPrint behavior) — fine
  for screen readers, but not veraPDF/PDF-UA-certification clean.
- No `<select>` dropdowns (inconsistent PDF viewer support) and no
  required-field (`/Ff`) enforcement; "required" is conveyed in the label and
  tooltip text.
- WeasyPrint's CSS grid and flex implementations misplace form widgets, so the
  template uses explicit rows with inline-block cells — keep that pattern when
  editing `templates/form.html.j2` / `form.css`.
