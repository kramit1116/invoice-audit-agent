"""Command line entry point: `invoice-audit <command>`."""

import argparse
import getpass
import json
import os
import sys
from pathlib import Path
from typing import Any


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
    if args.reader == "claude" and not _confirm_claude_cost(samples, parsed, args.confirm):
        return 0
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


def _confirm_claude_cost(samples: list[Any], parsed: list[Any], confirmed: bool) -> bool:
    """Print what a paid run may cost and go on only when --confirm is given."""
    from invoice_audit.documents.layout import document_lines
    from invoice_audit.evals.setup import claude_budget
    from invoice_audit.extraction.model_reader import SYSTEM, document_prompt

    budget = claude_budget()
    chars = [len(SYSTEM) + len(document_prompt(document_lines(p.document))) for p in parsed]
    # One call per invoice, and a second when the first answer has doubts: count two to be safe.
    typical = sum(budget.cost(c // 3 + 1, 1500) for c in chars)
    worst = sum(budget.worst_case(c, 3000) for c in chars) * 2
    print(
        f"{len(samples)} invoices, model price in/out per million tokens: "
        f"{budget.input_per_mtok}/{budget.output_per_mtok} USD"
    )
    print(f"estimate, one call each: {typical:.4f} USD; worst case with repairs: {worst:.4f} USD")
    print(f"hard stop: {budget.limit_usd} USD (the run stops before a call that could pass it)")
    if not confirmed:
        print("nothing was sent. Add --confirm to run.")
    return confirmed


def _migrate(_: argparse.Namespace) -> int:
    from invoice_audit.db.session import migrate

    migrate(os.environ["OWNER_DATABASE_URL"])  # not a setting, so the API and worker never need it
    print("database is up to date")
    return 0


def _api(args: argparse.Namespace) -> int:
    import uvicorn

    uvicorn.run(
        "invoice_audit.api.app:create_app",
        factory=True,
        host=args.host,
        port=args.port,
        log_config=None,
        access_log=False,
        timeout_graceful_shutdown=5,  # live event streams would otherwise hold the process
    )
    return 0


def _openapi(args: argparse.Namespace) -> int:
    from invoice_audit.api.app import create_app

    schema = json.dumps(create_app().openapi(), indent=1, ensure_ascii=False)
    args.out.write_text(schema + "\n", "utf-8")
    return 0


def _worker(_: argparse.Namespace) -> int:
    from invoice_audit.runtime import run_worker

    run_worker()
    return 0


def _mcp(_: argparse.Namespace) -> int:
    from invoice_audit.db.session import make_engine
    from invoice_audit.mcp_server.server import make_server
    from invoice_audit.settings import get_settings

    url = get_settings().mcp_database_url
    if url is None:
        print("APP_MCP_DATABASE_URL is not set", file=sys.stderr)
        return 2
    make_server(make_engine(url.get_secret_value())).run("stdio")
    return 0


def _add_user(args: argparse.Namespace) -> int:
    from invoice_audit.runtime import add_user

    password = os.environ.get("NEW_USER_PASSWORD") or getpass.getpass("Password: ")
    print(add_user(args.email, args.name, args.role, password))
    return 0


def _seed(args: argparse.Namespace) -> int:
    from invoice_audit.runtime import seed

    print(seed(args.count))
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
    evaluation.add_argument("--confirm", action="store_true", help="allow a paid claude run")
    evaluation.set_defaults(run=_eval)

    for name, run, text in (
        ("migrate", _migrate, "create or update the tables (needs OWNER_DATABASE_URL)"),
        ("worker", _worker, "process invoices until stopped"),
        ("mcp", _mcp, "run the read-only MCP server on standard input and output"),
    ):
        commands.add_parser(name, help=text).set_defaults(run=run)

    api = commands.add_parser("api", help="run the HTTP API")
    api.add_argument("--host", default="127.0.0.1")
    api.add_argument("--port", type=int, default=8000)
    api.set_defaults(run=_api)

    openapi = commands.add_parser("openapi", help="write the API description for the web client")
    openapi.add_argument("--out", type=Path, default=root / "web/openapi.json")
    openapi.set_defaults(run=_openapi)

    user = commands.add_parser("add-user", help="add an account")
    user.add_argument("email")
    user.add_argument("--name", required=True)
    user.add_argument("--role", choices=["reviewer", "admin"], default="reviewer")
    user.set_defaults(run=_add_user)

    sample = commands.add_parser("seed", help="load demo accounts, records and invoices")
    sample.add_argument("--count", type=int, default=24)
    sample.set_defaults(run=_seed)

    args = parser.parse_args()
    code: int = args.run(args)
    return code


if __name__ == "__main__":
    sys.exit(main())
