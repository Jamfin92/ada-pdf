# ada-pdf

A harness for generating **ADA-compliant, tagged, fillable PDF forms** whose
labels and fields are announced in the correct order by screen readers and
read-aloud features in Adobe Acrobat, Microsoft Edge, and Firefox.

Forms are defined as declarative Python specs, rendered to semantic HTML/CSS,
converted to a tagged PDF (PDF/UA-1 variant) by WeasyPrint, then repaired by a
pikepdf post-processor and checked by an automated verifier.

Forms can be **pre-filled** from a JSON values file, in two flavors:

- **Interactive (default):** real AcroForm fields with `/V` set and baked
  appearance streams — correct name/role/value for Acrobat and full screen
  readers (NVDA, JAWS), still editable by the recipient.
- **Flattened (`--flatten`):** values rendered as plain tagged text in
  label-then-value reading order. This is the variant for browser/OS
  read-aloud tools (Edge/Chrome Read Aloud, macOS Spoken Content): those
  engines voice extracted *text content* and ignore form widgets entirely, no
  matter how well-tagged, so only a flattened build is reliably read aloud by
  them.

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
- Text-field `/DA` rewritten to a standard `/Helv` font (WeasyPrint's `/DA`
  points at a subset Identity-H font that viewers can't encode typed text
  with), and `/AP` appearance streams baked for every text field from its
  `/V`, with `NeedAppearances` off — so pre-filled values render in every
  viewer, including ones that never regenerate appearances.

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

# pre-fill from a JSON mapping of field name -> value (bool for checkboxes)
python -m ada_pdf build user_information --values examples/user_information.values.json

# read-aloud variant: values as tagged text content, no form fields
python -m ada_pdf build user_information --values examples/user_information.values.json --flatten

# re-verify an existing PDF; --dump prints the field/tab-order table
# and a structure-tree summary
python -m ada_pdf verify output/user_information.pdf --spec user_information --dump
python -m ada_pdf verify output/user_information_flat.pdf --spec user_information \
    --values examples/user_information.values.json --flattened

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
back-links; the tag tree reads `H1` then one `H2` per section, with each label
preceding its field; supplied `--values` are stored in `/V` with baked `/AP`
streams; for `--flattened` builds, extracted text contains title, label, and
value strictly in reading order (the machine proof of what read-aloud tools
voice); and a second, independent parser (pypdf) sees the same fields and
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

- Checkbox glyphs use non-embedded ZapfDingbats and text-field `/DA`/`/AP`
  use non-embedded Helvetica (standard-14) — fine for screen readers and all
  mainstream viewers, but not veraPDF/PDF-UA-certification clean.
- Interactive (non-flattened) builds are announced correctly by full screen
  readers, but browser/OS read-aloud features skip form widgets by design;
  use `--flatten` for those.
- No `<select>` dropdowns (inconsistent PDF viewer support) and no
  required-field (`/Ff`) enforcement; "required" is conveyed in the label and
  tooltip text.
- WeasyPrint's CSS grid and flex implementations misplace form widgets, so the
  template uses explicit rows with inline-block cells — keep that pattern when
  editing `templates/form.html.j2` / `form.css`.
