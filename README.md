# myDataExplored · Self-Service Data Engineering & Observability

**What happens to a dashboard when yesterday’s refresh is late or incomplete?** The workspace rejects the candidate, shows the failed checks and keeps the last valid snapshot available. Explore a synthetic incident, publish a CSV and save an aggregate view without writing SQL.

[Verification runs](https://github.com/ricscar2570/myDataExplored/actions/workflows/verify.yml) · [Data contract](docs/contract.md) · [Runbook](docs/runbook.md) · [Benchmarks](evidence/README.md)

## Try the workspace

Use Python 3.12 on Linux from the repository root. No AWS credentials, production database or external notification service is required.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r explorer/requirements.txt
python -m explorer.service --demo
```

Open [the local workspace](http://127.0.0.1:8765). The demo seeds three products only when the catalog is empty.

1. Choose **support**. Expand the most recent run. Its snapshot is late, so the active release still contains 1,570 rows.
2. Select **orders**, group by day and filter for **Direct**. Save the view and export the displayed result.
3. Choose **Publish CSV**, download the sample and upload it with the supplied defaults. Four rows should produce three groups and a total of 1,330.
4. Submit the same sample with five expected rows. Inspect the volume failure. The original four rows remain queryable. Retry with four to resolve the incident without duplicating data.

For a portable read-only demonstration run `python -m explorer.atlas` and open `.local/myDataExplored.html`. The file is generated from synthetic fixtures, never from a user's local catalog. A copy is available from the **myDataExplored-demo** artifact in CI.

## Architecture

```mermaid
flowchart TD
    UI["Loopback browser · CSV"] --> S["Private staged copy and SHA-256"]
    CLI["Batch CLI · CSV or Parquet"] --> S
    S --> C["DuckDB contract and profile"]
    C --> Q["Quality and distribution gates"]
    Q -->|Failed| F["Blocked run with reasons"]
    Q -->|Unchanged| R["Replay receipt"]
    Q -->|Passed| V["Immutable snapshot and pointer swap"]
    V --> A["Active catalog"]
    A --> E["Grouped queries and saved views"]
    F --> H["History and metrics"]
    R --> H
    V --> H
```

The Python package under explorer is the runnable platform. One process owns the DuckDB file. Browser requests share a lock. All input is synthetic in the supplied demonstrations. The HTTP service is intended for a trusted local machine.

## Batch and observability

Stop the web process before opening the same database with the CLI. A separate path works for unattended jobs.

```bash
python -m explorer --db .local/job.duckdb publish daily explorer/ui/sample.csv \
  --owner Operations --expected 4 --as-of 2026-06-29T12:00:00Z
python -m explorer --db .local/job.duckdb query daily --dimension category --metric total
python -m explorer --db .local/job.duckdb history daily
python -m explorer --db .local/job.duckdb metrics
```

Blocked publication exits with code 2 and a JSON receipt. The browser service exposes [Prometheus text metrics](http://127.0.0.1:8765/metrics). See the [runbook](docs/runbook.md) for retry behavior and incident handling.

## Verification

```bash
pip install -r tests/requirements.txt
coverage run --source=explorer -m pytest -q
coverage run --append --source=explorer -m explorer.atlas
coverage run --append --source=explorer -m explorer.benchmark
coverage report -m --fail-under=95
python -m explorer.benchmark --rows 10000000
```

The [workflow](.github/workflows/verify.yml) independently runs the Python suite, browser acceptance, Express data route with disposable MongoDB and the React dashboard tests. Coverage applies to explorer only. The benchmark checks every input key and all 100,000 aggregates.

## Original application

The [historical Node and React prototype](https://github.com/ricscar2570/myDataExplored/tree/f7b8d40f35e4eeb5bd2b074f368f89dbf6ada4b4) remains under backend and frontend. Both original npm manifests failed JSON parsing. This branch fixes the manifests, restores the dashboard test path and tests the existing data router separately. The original server still refers to missing modules and contains an unfinished SQL route. The full legacy server, payment, messaging, AI and remote database integrations are outside the verified path. Do not start it or supply credentials for this demo.
