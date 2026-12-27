"""Noninteractive jobs share the exact same gates as the workspace."""
import argparse
import json
from pathlib import Path
from . import core


def main(args=None):
    cli = argparse.ArgumentParser()
    cli.add_argument("--db", type=Path, default=Path(".local/catalog.duckdb"))
    commands = cli.add_subparsers(dest="command", required=True)
    job = commands.add_parser("publish")
    job.add_argument("name")
    job.add_argument("file", type=Path)
    job.add_argument("--owner", required=True)
    job.add_argument("--expected", type=int, required=True)
    job.add_argument("--as-of", required=True)
    commands.add_parser("catalog")
    commands.add_parser("metrics")
    commands.add_parser("history").add_argument("name")
    read = commands.add_parser("query")
    read.add_argument("name")
    read.add_argument("--dimension", choices=core.DIMS, default="category")
    read.add_argument("--metric", choices=core.METRICS, default="total")
    read.add_argument("--category", default="")
    read.add_argument("--limit", type=int, default=100)
    opt = cli.parse_args(args)
    opt.db.parent.mkdir(exist_ok=True, parents=True)
    with core.connect(opt.db) as db:
        if opt.command == "metrics":
            print(core.metrics(db), end="")
            return 0
        if opt.command == "publish":
            result = core.load(db, opt.name, opt.owner, opt.file, opt.expected, opt.as_of)
        elif opt.command == "history":
            result = core.history(db, opt.name)
        elif opt.command == "query":
            result = core.query(db, opt.name, opt.dimension, opt.metric, opt.category, opt.limit)
        else:
            result = core.products(db)
        print(json.dumps(result, sort_keys=True))
        return 2 if opt.command == "publish" and result["state"] == "blocked" else 0


if __name__ == "__main__":
    raise SystemExit(main())
