"""Command-line interface: build / verify / list."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ada_pdf.specs import REGISTRY


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ada-pdf", description="Generate ADA-compliant fillable PDF forms."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_build = sub.add_parser("build", help="render, post-process, and verify a form")
    p_build.add_argument("spec", choices=sorted(REGISTRY))
    p_build.add_argument("-o", "--output", type=Path, default=None)
    p_build.add_argument("--keep-html", action="store_true",
                         help="write the intermediate HTML next to the PDF")
    p_build.add_argument("--skip-verify", action="store_true")

    p_verify = sub.add_parser("verify", help="verify accessibility of a built PDF")
    p_verify.add_argument("pdf", type=Path)
    p_verify.add_argument("--spec", required=True, choices=sorted(REGISTRY))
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
        out = args.output or Path("output") / f"{spec.id}.pdf"
        render_pdf(spec, out, keep_html=args.keep_html)
        report = fix(out, spec)
        print(f"built {out} (tooltips: {report.tooltips_set}, "
              f"structure: {report.structure_mode})")
        for w in report.warnings:
            print(f"warning: {w}", file=sys.stderr)
        if not args.skip_verify:
            vreport = verify(out, spec)
            print(vreport.render())
            return 0 if vreport.passed else 1
        return 0

    if args.command == "verify":
        from ada_pdf.verify import dump, verify

        spec = REGISTRY[args.spec]
        vreport = verify(args.pdf, spec)
        print(vreport.render())
        if args.dump:
            print()
            print(dump(args.pdf))
        return 0 if vreport.passed else 1

    return 2


if __name__ == "__main__":
    sys.exit(main())
