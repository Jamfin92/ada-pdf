from pathlib import Path

import pytest

from ada_pdf.postprocess import PostProcessReport, fix
from ada_pdf.render import render_pdf
from ada_pdf.spec import FormSpec
from ada_pdf.specs import REGISTRY


@pytest.fixture(scope="session")
def spec() -> FormSpec:
    return REGISTRY["user_information"]


@pytest.fixture(scope="session")
def built_pdf(spec, tmp_path_factory) -> tuple[Path, PostProcessReport]:
    out = tmp_path_factory.mktemp("build") / f"{spec.id}.pdf"
    render_pdf(spec, out)
    report = fix(out, spec)
    return out, report
