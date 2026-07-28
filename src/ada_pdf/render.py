"""Render a FormSpec to HTML and then to a tagged, fillable PDF."""

from __future__ import annotations

from importlib.resources import files
from pathlib import Path

from jinja2 import Environment, PackageLoader, select_autoescape

from ada_pdf.spec import FormSpec


def render_html(spec: FormSpec) -> str:
    env = Environment(
        loader=PackageLoader("ada_pdf", "templates"),
        autoescape=select_autoescape(["html", "j2"]),
    )
    css = files("ada_pdf.templates").joinpath("form.css").read_text()
    return env.get_template("form.html.j2").render(spec=spec, css=css)


def render_pdf(spec: FormSpec, out_path: Path, keep_html: bool = False) -> None:
    # Imported here so `ada-pdf list` works even if system Pango is missing.
    from weasyprint import HTML

    html = render_html(spec)
    if keep_html:
        out_path.with_suffix(".html").write_text(html)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    HTML(string=html).write_pdf(
        str(out_path),
        pdf_forms=True,
        pdf_variant="pdf/ua-1",
    )
