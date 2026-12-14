"""Command line entry point: `invoice-audit <command>`."""

import argparse
import json
import os
import sys
from pathlib import Path


def _data(args: argparse.Namespace) -> int:
    from invoice_audit.synth.dataset import PLANS, write

    for name in args.split or list(PLANS):
        count = write(PLANS[name], args.out)
        print(f"{name}: {count} documents in {args.out / name}")
    return 0


def _eval(args: argparse.Namespace) -> int:
    from invoice_audit.evals.run import evaluate, parse_all, run_information
    from invoice_audit.evals.setup import make_reader
    from invoice_audit.synth.dataset import load

    samples = load(args.data / f"{args.split}.jsonl")[: args.limit]
    parsed = parse_all(samples, args.data, args.data / "cache", args.parse_workers)
    reader, details = make_reader(args.reader, args.data / "recordings")
    result = evaluate(samples, parsed, reader)
    report = {
        "split": args.split,
        "reader": args.reader,
        "run": run_information(**details, parse_workers=args.parse_workers),
        **result,
    }
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"{args.split}-{args.reader}.json"
    path.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", "utf-8")
    audit, reading = result["audit"]["all"], result["reading"]["all"]
    print(f"{path}")
    print(
        f"  invoices {audit['invoices']}, fully correct {reading['fully_correct_invoices']}, "
        f"line F1 {reading['line_items']['f1']}"
    )
    print(
        f"  errors found {audit['recall']}, precision {audit['precision']}, "
        f"money found {audit['money_at_risk_found_share']}, "
        f"false alarms per 100 clean {audit['false_alarms_per_100_clean']}, "
        f"silent misses {audit['silent_misses']}"
    )
    return 0


def main() -> int:
    os.environ.setdefault("OMP_THREAD_LIMIT", "1")  # several Tesseract processes, one thread each
    parser = argparse.ArgumentParser(prog="invoice-audit")
    commands = parser.add_subparsers(required=True)
    root = Path(os.environ.get("INVOICE_AUDIT_ROOT", "."))

    data = commands.add_parser("data", help="generate the synthetic data sets")
    data.add_argument("--split", action="append")
    data.add_argument("--out", type=Path, default=root / "data")
    data.set_defaults(run=_data)

    evaluation = commands.add_parser("eval", help="evaluate a reader on one split")
    evaluation.add_argument("--split", default="dev")
    evaluation.add_argument("--reader", default="rules")
    evaluation.add_argument("--limit", type=int)
    evaluation.add_argument("--parse-workers", type=int, default=4)
    evaluation.add_argument("--data", type=Path, default=root / "data")
    evaluation.add_argument("--out", type=Path, default=root / "results")
    evaluation.set_defaults(run=_eval)

    args = parser.parse_args()
    code: int = args.run(args)
    return code


if __name__ == "__main__":
    sys.exit(main())
