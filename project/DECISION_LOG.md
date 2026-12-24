# Decision log (draft for review)

## User and problem

A property company receives overlapping listing records from multiple feeds. The goal is a usable canonical property catalog with explainable uncertainty, original evidence and a review workflow.

## Five decisions

1. Identify properties by normalized address, city and state. The seed file reuses property IDs for different addresses; matching on location separates those properties while normalizing street suffix variants. Unit identifiers remain distinct.
2. Reconcile each field with source-specific weights, weighted mode for categorical/discrete values and weighted median for numerical estimates. An extreme reported price can bias an average, so choose a reported value and retain conflict tags. Each source votes once per field.
3. Provide best-effort canonical values with explanatory tags and a human review queue. Retain null where evidence is absent, quarantine unusable identities and preserve reviewer overrides. Accept or reject records without discarding raw evidence.
4. Reconcile later CSVs against existing observations. Use an immutable raw observation table, import fingerprints, transaction locking, review versions, PostgreSQL and local SQLite. Preserve source records and the audit trail through redeploys.
5. Use FastAPI, React/TypeScript and a Docker Compose deployment on AWS Lightsail managed by Terraform. A single host and persistent PostgreSQL volume are straightforward to deploy at the challenge scale and allow a stable public URL.

## Assumptions and cuts

The source reliability weights and screening ranges are documented heuristics. Street abbreviations and known city aliases are safe normalization rules; ambiguous dates use a documented convention and receive review tags. Source feed arrival is the available freshness signal. Use only synthetic data. Keep the UI focused on importing, reviewing and exporting. Defer fuzzy matching, Jev-assisted suggestions, geocoding, predictive estimates, authentication, and complex multi-host infrastructure.

## What broke or was checked

The initial test expected 124 properties, based on simple address normalization. The actual engine returned 120. Inspection confirmed four additional groups had equivalent full and abbreviated street suffixes. The test was updated to the verified result. Browser verification found a mobile horizontal overflow caused by an absolutely positioned hidden label in a scrollable table; constraining it to the table fixed the issue. Docker PostgreSQL verification confirmed import concurrency, review persistence and survival of container recreation.

## Hosting and cost

Terraform targets the AWS Lightsail 2 GB Linux bundle with a static public IPv4 address and PostgreSQL on the instance disk, approximately $12/month before credits and optional extras. [AWS Lightsail pricing](https://aws.amazon.com/lightsail/pricing/). AWS deployment is pending. At a thousand concurrent users, globally serialized reconciliation writes, a single application instance and memory-heavy catalog responses would be the first scaling concerns.

## If I had one more week

1. Add labeled near-duplicate matching tests and human merge/split review.
2. Calibrate per-field source weights against verified historical results; evaluate Jev as a review assistant.
3. Harden authentication, observability, database migrations, backups and a managed database deployment.

Challenge start/end time, actual hours and deployment outcome will be completed with the applicant before submission.
