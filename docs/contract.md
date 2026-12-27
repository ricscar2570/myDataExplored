# Activity v1 · contract and lineage

A data product is a named series of complete snapshots. A successful publication replaces the active pointer. Each accepted table is retained. The model extends the original category and value pair with an independent event key and explicit UTC time.

| Column in order | Accepted representation | Why |
| --- | --- | --- |
| event_id | Unique positive integer, up to 18 digits, no leading zero | Exact grain for one full snapshot |
| timestamp | UTC text YYYY-MM-DDTHH:MM:SSZ, years 0001–9999 | Reproducible checks against a caller-supplied UTC reference time |
| category | ASCII letter followed by up to 47 letters, digits, spaces, underscores or hyphens | Stable aggregation key |
| value | Non-negative integer, up to nine digits | Exact totals, use a consistent unit per product |

Use UTF-8 comma-delimited CSV with a header, or trusted local Parquet with the same column names, order and field representations. Parquet timestamps must be strings under this contract. The browser accepts at most 1,000,000 bytes of CSV inside a JSON request of at most 2,000,000 bytes. Use the CLI for larger fixtures. The independent expected count must be between 1 and 10,000,000. Empty CSV lines do not count as events.

## Release rules

1. Check product name, team label, reference time and expected count. Owners are metadata, not authenticated identities. Existing product owners must match exactly.
2. Copy the file to private temporary storage, fingerprint those bytes and parse the copy. The watermark cannot go backwards from the last successful check. Byte-identical files still undergo quality checks.
3. Block schema drift, malformed fields, duplicate IDs, empty or mismatched volume and more than 100,000 categories. The newest event must be no more than 86,400 seconds behind the reference time and cannot be in the future.
4. Reject a volume decrease greater than 30% from the active release. For an otherwise valid replacement, compare the current and candidate category frequencies over the union of keys. Reject total variation distance above 0.40, calculated as half the sum of absolute frequency differences and rounded to eight decimals. These are demonstration thresholds.
5. On first valid publication or changed bytes, write a new snapshot, check its row count and total and atomically update the pointer and run ledger. A successful byte-for-byte replay keeps the existing version and advances the check time. A blocked candidate gets a receipt without changing the prior snapshot. Transport and storage failures may precede a receipt.

Each history entry links a run to the previous active version, a file digest, reference time, check results and processing duration. History in the app returns the latest 50 attempts. Saved views store the grouping, measure and category filter. They follow the current valid version. CSV exports identify that version in the filename and contain only the displayed groups. The UI displays up to 100 groups. The CLI allows up to 1,000.

## Boundaries

This application trusts a single local operator and synthetic inputs. No arbitrary SQL, cloud credentials, external database connection, automatic retention or multi-tenant identity service is part of the new workspace. Do not expose the HTTP listener through a public proxy. The hashes provide lineage within the local trust boundary. Upstream authenticity, data stewardship and production access control require separate systems.
