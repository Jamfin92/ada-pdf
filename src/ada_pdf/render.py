"""Render a FormSpec to HTML and then to a tagged, fillable PDF."""

from __future__ import annotations

from importlib.resources import files
from pathlib import Path

from jinja2 import Environment, PackageLoader, select_autoescape
from markupsafe import Markup

from ada_pdf.spec import Field, FormSpec, Values, validate_values


def group_rows(fields: tuple[Field, ...] | list[Field]) -> list[list[Field]]:
    """Pack fields into layout rows: full-width fields get their own row,
    single-width fields pair up two per row."""
    rows: list[list[Field]] = []
    for f in fields:
        if f.width == 2 or not rows or len(rows[-1]) == 2 or rows[-1][0].width == 2:
            rows.append([f])
        else:
            rows[-1].append(f)
    return rows


def render_html(
    spec: FormSpec, values: Values | None = None, flatten: bool = False
) -> str:
    env = Environment(
        loader=PackageLoader("ada_pdf", "templates"),
        autoescape=select_autoescape(["html", "j2"]),
    )
    env.filters["rows"] = group_rows
    css = files("ada_pdf.templates").joinpath("form.css").read_text()
    # The stylesheet is our own trusted file; autoescaping it would mangle
    # quoted selectors (input[type="text"]) inside <style>.
    return env.get_template("form.html.j2").render(
        spec=spec,
        css=Markup(css),
        values=validate_values(spec, values or {}),
        flatten=flatten,
    )


def render_pdf(
    spec: FormSpec,
    out_path: Path,
    keep_html: bool = False,
    values: Values | None = None,
    flatten: bool = False,
) -> None:
    # Imported here so `ada-pdf list` works even if system Pango is missing.
    from weasyprint import HTML

    html = render_html(spec, values=values, flatten=flatten)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if keep_html:
        out_path.with_suffix(".html").write_text(html)
    HTML(string=html).write_pdf(
        str(out_path),
        pdf_forms=True,
        pdf_variant="pdf/ua-1",
    )
