"""Command-line interface: build / verify / list."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from ada_pdf.specs import REGISTRY


def _load_values(spec, path: Path | None) -> dict | None:
    if path is None:
        return None
    from ada_pdf.spec import validate_values

    try:
        raw = json.loads(path.read_text())
        return validate_values(spec, raw)
    except (OSError, json.JSONDecodeError, ValueError) as e:
        print(f"error: bad values file {path}: {e}", file=sys.stderr)
        raise SystemExit(2)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ada-pdf", description="Generate ADA-compliant fillable PDF forms."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_build = sub.add_parser("build", help="render, post-process, and verify a form")
    p_build.add_argument("spec", choices=sorted(REGISTRY))
    p_build.add_argument("-o", "--output", type=Path, default=None)
    p_build.add_argument("--values", type=Path, default=None,
                         help="JSON mapping of field name to value; pre-fills the form")
    p_build.add_argument("--flatten", action="store_true",
                         help="render values as plain tagged text instead of form "
                              "fields, so read-aloud tools that only voice extracted "
                              "text hear label then value")
    p_build.add_argument("--keep-html", action="store_true",
                         help="write the intermediate HTML next to the PDF")
    p_build.add_argument("--skip-verify", action="store_true")

    p_verify = sub.add_parser("verify", help="verify accessibility of a built PDF")
    p_verify.add_argument("pdf", type=Path)
    p_verify.add_argument("--spec", required=True, choices=sorted(REGISTRY))
    p_verify.add_argument("--values", type=Path, default=None,
                          help="JSON values the PDF is expected to be filled with")
    p_verify.add_argument("--flattened", action="store_true",
                          help="the PDF was built with --flatten")
    p_verify.add_argument("--dump", action="store_true",
                          help="print field table and structure-tree summary")

    sub.add_parser("list", help="list available form specs")

    args = parser.parse_args(argv)

    if args.command == "list":
        for spec_id, spec in sorted(REGISTRY.items()):
            print(f"{spec_id}: {spec.title} ({len(spec.all_fields())} fields)")
        return 0

    if args.command == "build":
        from ada_pdf.postprocess import fix
        from ada_pdf.render import render_pdf
        from ada_pdf.verify import verify

        spec = REGISTRY[args.spec]
        values = _load_values(spec, args.values)
        suffix = "_flat" if args.flatten else ""
        out = args.output or Path("output") / f"{spec.id}{suffix}.pdf"
        render_pdf(spec, out, keep_html=args.keep_html, values=values,
                   flatten=args.flatten)
        report = fix(out, spec, flattened=args.flatten, values=values)
        print(f"built {out} (tooltips: {report.tooltips_set}, "
              f"structure: {report.structure_mode})")
        for w in report.warnings:
            print(f"warning: {w}", file=sys.stderr)
        if not args.skip_verify:
            vreport = verify(out, spec, values=values, flattened=args.flatten)
            print(vreport.render())
            return 0 if vreport.passed else 1
        return 0

    if args.command == "verify":
        from ada_pdf.verify import dump, verify

        spec = REGISTRY[args.spec]
        values = _load_values(spec, args.values)
        vreport = verify(args.pdf, spec, values=values, flattened=args.flattened)
        print(vreport.render())
        if args.dump:
            print()
            print(dump(args.pdf))
        return 0 if vreport.passed else 1

    return 2


if __name__ == "__main__":
    sys.exit(main())
