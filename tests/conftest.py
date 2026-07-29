from pathlib import Path

import pytest

from ada_pdf.postprocess import PostProcessReport, fix
from ada_pdf.render import render_pdf
from ada_pdf.spec import FieldType, FormSpec
from ada_pdf.specs import REGISTRY


@pytest.fixture(scope="session")
def spec() -> FormSpec:
    return REGISTRY["user_information"]


@pytest.fixture(scope="session")
def sample_values(spec) -> dict[str, str | bool]:
    values: dict[str, str | bool] = {}
    for i, f in enumerate(spec.all_fields()):
        if f.type == FieldType.CHECKBOX:
            values[f.name] = i % 2 == 0
        else:
            values[f.name] = f"val-{f.name}"
    return values


@pytest.fixture(scope="session")
def built_pdf(spec, tmp_path_factory) -> tuple[Path, PostProcessReport]:
    out = tmp_path_factory.mktemp("build") / f"{spec.id}.pdf"
    render_pdf(spec, out)
    report = fix(out, spec)
    return out, report


@pytest.fixture(scope="session")
def built_prefilled_pdf(spec, sample_values, tmp_path_factory) -> tuple[Path, PostProcessReport]:
    out = tmp_path_factory.mktemp("build_filled") / f"{spec.id}.pdf"
    render_pdf(spec, out, values=sample_values)
    report = fix(out, spec, values=sample_values)
    return out, report


@pytest.fixture(scope="session")
def built_flat_pdf(spec, sample_values, tmp_path_factory) -> tuple[Path, PostProcessReport]:
    out = tmp_path_factory.mktemp("build_flat") / f"{spec.id}_flat.pdf"
    render_pdf(spec, out, values=sample_values, flatten=True)
    report = fix(out, spec, flattened=True)
    return out, report
