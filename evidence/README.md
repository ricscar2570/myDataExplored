# Synthetic benchmark

[Machine-readable observations](benchmark.jsonl) · [Benchmark implementation](../explorer/benchmark.py)

Fresh Python 3.12.16 processes on shared Linux x86-64, DuckDB 1.4.4, two threads, 1 GB DuckDB memory setting. Peak process RSS can exceed the engine setting. The largest observed peak was 1,541,860 KiB. No cloud backend or network data source is used.

| Rows | Groups | Load seconds | Rows/s | Replay seconds | Median query ms | Mismatches |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000,000 | 100,000 | 1.0030 | 997,050 | 0.7146 | 45.076 | 0 |
| 10,000,000 | 100,000 | 11.2820 | 886,371 | 9.2338 | 469.983 | 0 |
| 10,000,000 | 100,000 | 9.7638 | 1,024,187 | 5.7005 | 283.239 | 0 |
| 10,000,000 | 100,000 | 9.0408 | 1,106,094 | 7.9636 | 355.924 | 0 |

Median of the three large runs was 9.7638 seconds to publish, 1,024,187 rows per second, 7.9636 seconds to revalidate an identical snapshot and 355.924 ms for the median of per-run median query times. These measurements depend on filesystem cache, hardware and contention. They do not predict production throughput.

## What the timer includes

A generated Parquet file contains sequential event IDs, a constant UTC time, 100,000 repeating categories and a deterministic integer signal. The large files were each 15,777,850 bytes. This highly compressible fixture exercises cardinality and equality checks. It does not represent skewed inputs, an arbitrary CSV workload or a distributed system.

Publication timing starts after fixture creation. It includes a private copy, digest, typed parsing, quality checks, uniqueness, snapshot materialization, reconciliation and transaction commit. The replay clock covers revalidation without a new snapshot. A separate pass checks every row against the generating formula, verifies total value 5,005,000,000 at 10 million rows and compares all 100,000 groups against a Python reference. Each run then issues ten aggregate queries ordered by total with a 100-row result limit. The benchmark measures engine calls without HTTP rendering.

## Repeat from the project root

```bash
for rows in 1000000 10000000 10000000 10000000; do
  python -m explorer.benchmark --rows "$rows"
done
```

CI repeats the small workload under coverage and runs the large workload separately. Compare the machine-readable output in the platform-benchmark artifact. The browser job separately checks four concurrent clients making eight submissions, one accepted version, seven replay receipts and unchanged results after a rejected refresh.
