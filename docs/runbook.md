# Operating the local workspace

## Diagnose a refresh

Use the catalog to find a product and expand its newest run. A blocked status refers to the latest attempted refresh. The preview and summary still describe the active snapshot. For a first failure with no active release, use the JSON receipt or the CLI history command. Product checks use the batch reference time, so freshness is measured at ingestion only. A silent upstream outage without a new check requires an external scheduler.

| Signal | Operator action |
| --- | --- |
| schema or parse | Compare field order and spelling with the sample. Repair the source and retry. |
| validity or uniqueness | Reconcile upstream keys, timestamp format, value range and null counts. |
| volume or volume_drop | Check the independent manifest, missing partitions and late delivery. Rebuild a complete snapshot. |
| out_of_order or freshness | Check UTC clocks and latest event, then provide an authoritative reference time. |
| cardinality or distribution_shift | Inspect category renames and upstream coverage. Investigate legitimate domain changes under a new product contract. |
| storage error | Stop the writer, inspect local free space and verify the active pointer before retrying. |

## Metrics

Scrape /metrics while the local process is running. A simple alert expression is `mde_blocked == 1`. Run counts are cumulative across the catalog. There are no outbound alerts.

| Series | Meaning |
| --- | --- |
| mde_runs_total | Receipt count by published, replay or blocked state |
| mde_rows | Active row count by product |
| mde_categories | Active category count |
| mde_lag_s | Age of newest event at the last successful check in seconds |
| mde_blocked | One when the last refresh of an active product was rejected |

## Recovery and concurrency

All browser operations are serialized inside a single process. Simultaneous submissions of the same valid file should yield one publication and subsequent replays. The database uses local transactions. Tests inject failures before snapshot creation, catalog update and receipt insertion and verify that the previous pointer and totals survive.

Stop the process and close the database before copying a backup. Keep backups private. Restore to a new path and verify the catalog, history and an independent aggregate before using that copy. Snapshots can grow without bound. Disk space, durable off-host backup, distributed writers and continuous alert delivery are outside this demo.

The historical Express tests use a fresh randomly named database on a disposable MongoDB service mapped to loopback in CI. The fixture never imports the original server or its environment configuration. React tests simulate HTTP responses. The Playwright job runs the new app over real loopback HTTP and checks CSV publication, blocked refreshes, saved views, exports, concurrent retries, mobile layout and offline use.
