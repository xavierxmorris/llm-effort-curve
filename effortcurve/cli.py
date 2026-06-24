"""Command-line interface for the effort-curve harness.

    effortcurve sweep    --provider mock --tasks evalsets/example_tasks.yaml --out runs/mock.jsonl
    effortcurve analyze  --in runs/mock.jsonl --out-dir runs/mock_report
    effortcurve annotate --in runs/mock.jsonl --out runs/mock_report/annotations.md
    effortcurve all      --provider mock --tasks evalsets/example_tasks.yaml --out-dir runs/mock_report

Run `effortcurve <command> -h` for per-command options.
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import Optional


def _add_common_sweep_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--provider", default="mock",
                   help="mock | openai | anthropic | azure")
    p.add_argument("--model", default=None, help="Model id / Azure deployment name.")
    p.add_argument("--tasks", default="evalsets/example_tasks.yaml")
    p.add_argument("--efforts", default=None,
                   help="Comma-separated effort levels. Default: provider's full set.")
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--max-tokens", type=int, default=8000)
    p.add_argument("--concurrency", type=int, default=4)
    p.add_argument("--prices", default=None, help="Path to a pricing YAML override.")
    p.add_argument("--seed", type=int, default=7, help="Mock provider seed.")
    p.add_argument("--no-resume", action="store_true",
                   help="Ignore existing rows and re-run everything.")


def _build_provider(args):
    from .providers import get_provider
    kw = {}
    if args.model:
        # 'model' or 'deployment' depending on provider; pass both keys.
        kw["model"] = args.model
        kw["deployment"] = args.model
    if args.provider == "mock":
        kw["seed"] = args.seed
    return get_provider(args.provider, **kw)


def _efforts_for(args, provider) -> list[str]:
    if args.efforts:
        return [e.strip() for e in args.efforts.split(",") if e.strip()]
    return provider.supported_efforts()


def cmd_sweep(args) -> int:
    from .sweep import load_tasks, run_sweep
    provider = _build_provider(args)
    tasks = load_tasks(args.tasks)
    efforts = _efforts_for(args, provider)
    print(f"Provider={provider.name} model={getattr(provider,'model','?')} "
          f"efforts={efforts} tasks={len(tasks)} repeats={args.repeats}")
    run_sweep(
        provider=provider, tasks=tasks, efforts=efforts, out_jsonl=args.out,
        repeats=args.repeats, max_tokens=args.max_tokens,
        concurrency=args.concurrency, prices_path=args.prices,
        resume=not args.no_resume,
    )
    return 0


def cmd_analyze(args) -> int:
    from .analyze import load_records, make_plots, write_summary, aggregate, find_knee
    records = load_records(args.infile)
    if not records:
        print("No records found.", file=sys.stderr)
        return 1
    os.makedirs(args.out_dir, exist_ok=True)
    plots = make_plots(records, args.out_dir)
    summary = write_summary(records, os.path.join(args.out_dir, "summary.md"))
    knee = find_knee(aggregate(records))
    print("Charts:")
    for p in plots:
        print(f"  - {p}")
    print(f"Summary: {summary}")
    print(f"Knee (quality vs cost): {knee}")
    return 0


def cmd_annotate(args) -> int:
    from .analyze import load_records
    from .annotator import build_annotation_report
    records = load_records(args.infile)
    if not records:
        print("No records found.", file=sys.stderr)
        return 1
    out = build_annotation_report(records, args.out, max_examples=args.max_examples)
    print(f"Annotation report: {out}")
    return 0


def cmd_all(args) -> int:
    out_dir = args.out_dir
    os.makedirs(out_dir, exist_ok=True)
    jsonl = os.path.join(out_dir, "runs.jsonl")
    args.out = jsonl
    rc = cmd_sweep(args)
    if rc:
        return rc
    args.infile = jsonl
    rc = cmd_analyze(args)
    if rc:
        return rc
    args.out = os.path.join(out_dir, "annotations.md")
    args.max_examples = getattr(args, "max_examples", 4)
    return cmd_annotate(args)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="effortcurve", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p_sweep = sub.add_parser("sweep", help="Run the effort sweep -> JSONL.")
    _add_common_sweep_args(p_sweep)
    p_sweep.add_argument("--out", default="runs/runs.jsonl")
    p_sweep.set_defaults(func=cmd_sweep)

    p_an = sub.add_parser("analyze", help="Aggregate JSONL -> charts + summary.")
    p_an.add_argument("--in", dest="infile", required=True)
    p_an.add_argument("--out-dir", default="runs/report")
    p_an.set_defaults(func=cmd_analyze)

    p_anno = sub.add_parser("annotate", help="Scan transcripts -> flag report.")
    p_anno.add_argument("--in", dest="infile", required=True)
    p_anno.add_argument("--out", default="runs/report/annotations.md")
    p_anno.add_argument("--max-examples", type=int, default=4)
    p_anno.set_defaults(func=cmd_annotate)

    p_all = sub.add_parser("all", help="sweep + analyze + annotate in one go.")
    _add_common_sweep_args(p_all)
    p_all.add_argument("--out-dir", default="runs/report")
    p_all.add_argument("--max-examples", type=int, default=4)
    p_all.set_defaults(func=cmd_all)

    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
