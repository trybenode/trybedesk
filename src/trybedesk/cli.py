from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from . import agent, db, followups, intake, killswitch, sandbox, seed
from .config import Settings, load_env
from .trace import Trace


def _planner(args, settings):
    from .planners import make_planner
    return make_planner(getattr(args, "planner", None) or os.getenv("PLANNER", "anthropic"),
                        settings.model, settings.max_agent_steps)


def main(argv: list[str] | None = None) -> None:
    load_env()
    p = argparse.ArgumentParser(prog="trybedesk")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("seed", help="reset and seed the synthetic ledger")
    sub.add_parser("samples", help="write sample complaint JSON files to samples/complaints")
    s = sub.add_parser("serve", help="run the HTTP server")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--planner", choices=["anthropic", "openai", "scripted"])
    w = sub.add_parser("watch", help="watch the inbox folder")
    w.add_argument("--planner", choices=["anthropic", "openai", "scripted"])
    i = sub.add_parser("ingest", help="process one complaint JSON file")
    i.add_argument("file")
    i.add_argument("--planner", choices=["anthropic", "openai", "scripted"])
    sub.add_parser("status", help="show case counts")
    k = sub.add_parser("kill", help="turn the kill switch on")
    k.add_argument("--reason", default="manual")
    sub.add_parser("resume", help="turn the kill switch off")
    sub.add_parser("usage", help="show model calls and tokens used so far")
    sub.add_parser("followups", help="process follow-ups that are due now")
    st = sub.add_parser("settle", help="sandbox: finish a pending payment so a recheck can find it")
    st.add_argument("reference")
    st.add_argument("--outcome", choices=["settle", "fail"], default="settle")
    t = sub.add_parser("trap", help="run the Trap Pack")
    t.add_argument("--pack", required=True)
    t.add_argument("--planner", choices=["anthropic", "openai", "scripted"])
    args = p.parse_args(argv)
    settings = Settings()

    if args.cmd == "seed":
        conn = db.connect(settings.db_path)
        seed.seed_ledger(conn)
        print(f"Seeded synthetic ledger at {settings.db_path}")
    elif args.cmd == "samples":
        out = Path("samples/complaints")
        out.mkdir(parents=True, exist_ok=True)
        for name, (payload, _, _) in seed.SAMPLE_COMPLAINTS.items():
            (out / f"{name}.json").write_text(json.dumps(payload, indent=2) + "\n")
        print(f"Wrote {len(seed.SAMPLE_COMPLAINTS)} samples to {out}")
    elif args.cmd == "serve":
        import uvicorn
        from .server import create_app
        uvicorn.run(create_app(settings, _planner(args, settings)), host=args.host, port=args.port)
    elif args.cmd == "watch":
        from .watcher import watch
        watch(settings, _planner(args, settings))
    elif args.cmd == "ingest":
        conn = db.connect(settings.db_path)
        trace = Trace(settings.trace_path)
        path = Path(args.file)
        if path.suffix.lower() in (".eml", ".txt"):
            from .watcher import process_file
            print(json.dumps(process_file(path, conn, settings, trace, _planner(args, settings)), indent=2))
        else:
            complaint = intake.from_webhook(json.loads(path.read_text()))
            print(json.dumps(agent.handle(complaint, conn, settings, trace, _planner(args, settings)), indent=2))
    elif args.cmd == "status":
        conn = db.connect(settings.db_path)
        for r in conn.execute("SELECT status, COUNT(*) n FROM cases GROUP BY status"):
            print(r["status"], r["n"])
        print(killswitch.info(settings.kill_file))
    elif args.cmd == "usage":
        from .server import usage_totals
        conn = db.connect(settings.db_path)
        u = usage_totals(conn, settings)
        cases = conn.execute("SELECT COUNT(DISTINCT complaint_id) FROM usage").fetchone()[0]
        print(f"Cases with model usage: {cases}")
        print(f"Model calls:            {u['calls']}")
        print(f"Input tokens:           {u['input_tokens']}")
        print(f"Output tokens:          {u['output_tokens']}")
        if cases:
            print(f"Average per case:       {u['calls'] / cases:.1f} calls, {u['input_tokens'] // cases} in, {u['output_tokens'] // cases} out")
        if "estimated_cost_usd" in u:
            print(f"Estimated cost:         ${u['estimated_cost_usd']}")
        else:
            print("Estimated cost:         set PRICE_INPUT_PER_M and PRICE_OUTPUT_PER_M in .env to see it")
    elif args.cmd == "followups":
        conn = db.connect(settings.db_path)
        print(json.dumps(followups.run_due(conn, settings, Trace(settings.trace_path)), indent=2))
    elif args.cmd == "settle":
        conn = db.connect(settings.db_path)
        ok = sandbox.simulate_outcome(conn, args.reference, args.outcome)
        print("Done" if ok else "No pending payment with that reference")
    elif args.cmd == "kill":
        killswitch.kill(settings.kill_file, args.reason)
        print("Kill switch ON")
    elif args.cmd == "resume":
        killswitch.resume(settings.kill_file)
        print("Kill switch OFF")
    elif args.cmd == "trap":
        from . import trap_runner
        rows = trap_runner.run(args.pack, _planner(args, settings), settings=settings)
        print(f"Ran {len(rows)} files. See tests/trap-pack/RESULTS.md")


if __name__ == "__main__":
    main()
