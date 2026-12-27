"""Measure checked publication and replay, never just a SELECT count."""
import argparse
import json
from pathlib import Path
import resource
import statistics
import tempfile
import time

from .core import connect, load, query, table

AS_OF = "2026-01-31T12:00:00Z"


def measure(root, n):
    if n < 100000 or n > 10000000 or n % 100000:
        raise ValueError("use multiples of 100000 up to 10000000")
    path = root/"facts.parquet"
    with connect(root/"lab.duckdb") as db:
        db.sql("""select i+1 as event_id, '2026-01-31T11:00:00Z' as "timestamp",
            'C'||(i%100000) as category, (i%1000)+1 as "value"
            from range(?) seq(i)""", params=[n]).write_parquet(str(path), compression="zstd")
        timings = []
        for state in ["published", "replay"]:
            start = time.perf_counter()
            result = load(db, "synthetic", "Operations", path, n, AS_OF)
            timings.append(time.perf_counter()-start)
            if result["state"] != state:
                raise ValueError(result)
        version = result["active"]
        if result["profile"]["total"] != n*1001//2:
            raise ValueError("total mismatch")
        start = time.perf_counter()
        mismatches = db.execute(f"""select count(*) from {table(version)}
          where category != 'C'||((id-1)%100000) or amount != 1+(id-1)%1000
             or id not between 1 and ? or ts != timestamp '2026-01-31 11:00:00'""", [n]).fetchone()[0]
        groups = dict(db.execute(f"select category,sum(amount) from {table(version)} group by 1").fetchall())
        if mismatches or groups != {f"C{i}": (1+i%1000)*(n//100000) for i in range(100000)}:
            raise ValueError("group mismatch")
        verify = time.perf_counter()-start
        latency = []
        for _ in range(10):
            start = time.perf_counter()
            result = query(db, "synthetic", "category", "total")
            latency.append(1000*(time.perf_counter()-start))
            if not result["truncated"] or result["rows"][0] != ("C10999", n//100):
                raise ValueError(result["rows"][:1])
    return dict(rows=n, groups=len(groups), parquet_bytes=path.stat().st_size,
                load_seconds=round(timings[0], 4), rows_per_second=round(n/timings[0]),
                replay_seconds=round(timings[1], 4), verify_seconds=round(verify, 4),
                median_query_ms=round(statistics.median(latency), 3),
                max_query_ms=round(max(latency), 3), mismatches=mismatches,
                max_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=1000000)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        print(json.dumps(measure(Path(work), args.rows), sort_keys=True))
