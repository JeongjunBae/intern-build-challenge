# Decision Log

## The user and the problem, in my own words

Property operations teams pull listings from five inconsistent sources—county records, partner feeds, agent spreadsheets, a legacy system, and manual entry—and end up arguing over whose numbers are right. Property Ledger gives them one auditable canonical catalog where safe formatting fixes happen automatically, uncertain values land in a review queue with full source evidence, and verified data exports cleanly.

## Five decisions I made

1. **Decision:** Identify properties by normalized `(address, city, state)` while keeping unit identifiers distinct.
   - **Options:** Key on the CSV `id` column; auto-merge fuzzy addresses; or use a deterministic normalized location key.
   - **Why:** `messy-properties.csv` reuses IDs (e.g., `P118`) across unrelated houses. Keying on normalized address/city/state merges formatting and suffix variants cleanly without risking silent cross-unit merges.
2. **Decision:** Reconcile each field using field-group source weights with weighted mode (categorical/discrete) and weighted median (numerical), capped at one vote per source.
   - **Options:** Latest import wins; cheapest price wins; simple average; or weighted mode/median per field group.
   - **Why:** Averages get distorted by `$12` or `$9,999,999` outliers, and source reliability varies by field—County Records are strongest on physical specs while Agent Spreadsheets and Partner Feeds are more reliable on listing prices and estimates.
3. **Decision:** Use TypeSafe Jev only for near-duplicate address ranking with mandatory human confirmation, never for inventing missing fields.
   - **Options:** Ask an LLM to impute missing beds/baths and clean records; skip AI matching entirely; or pair deterministic address blocking with Jev `Noul` probabilities and human merge confirmation.
   - **Why:** Guessing missing bedrooms from square footage undermines trust in the ledger. Jev's calibrated yes/no probabilities fit near-duplicate ranking well, and requiring a reviewer to click **Confirm merge** or **Keep separate** keeps every merge auditable while saving confirmed aliases for future imports.
4. **Decision:** Store immutable raw observations with cumulative imports, optimistic concurrency (`version`), and import rollback.
   - **Options:** Overwrite canonical rows on each upload; or keep append-only observations with batch fingerprints, transaction write locking, and rollback.
   - **Why:** Keeping every raw observation preserves full lineage, prevents duplicate uploads from double-voting, retains human overrides across new imports, and lets a team undo a bad feed cleanly.
5. **Decision:** Deploy on a single AWS Lightsail 2 GB instance with Terraform, Docker Compose, PostgreSQL 16, and Caddy HTTPS at `https://ledger.wiycs.org`.
   - **Options:** Vercel serverless + external managed Postgres; AWS ECS + RDS; or Lightsail + Terraform + Docker Compose.
   - **Why:** FastAPI with SQLAlchemy and PostgreSQL advisory locks fits a stateful container stack naturally. Lightsail with Terraform is fast to provision, reproducible, inexpensive, and avoids over-engineering.

## Assumptions

- Source reliability weights and outlier screening ranges (`$10k–$5M` for list price, `300–12,000 sqft` for floor area) are residential heuristics; commercial or luxury portfolios would require recalibrating those thresholds.
- Slash dates assume `MM/DD/YYYY` and dash dates assume `DD-MM-YYYY`; listing dates are treated as source-specific events rather than conflicts.
- All data is synthetic, and the demo catalog is shared publicly without user login.

## What I cut

- Authentication/roles, managed RDS/multi-host infrastructure, geocoding, AI imputation of missing physical fields, and wiring the **Rules** tab draft editor (`localStorage` UI prototype) to live backend rules. Cutting these kept the 24-hour build focused on a dependable end-to-end import → reconcile → review → merge → export workflow.

## What broke

- **Test expectation mismatch:** An AI-written test expected 124 properties from `messy-properties.csv` instead of 120; inspecting the raw rows confirmed 4 valid street-suffix matches (`Ave/Avenue`, `Dr/Drive`, `St/Street`), so I fixed the test and added unit coverage.
- **Mobile horizontal overflow:** Browser testing caught overflow caused by an absolutely positioned hidden label inside a scrollable table; constraining it to the table container resolved it.
- **Zero near-duplicates in seed data:** Running **Scan for duplicates** on the 120-property catalog returned 0 pairs because deterministic normalization already merged all same-number suffix variants. I added `data/jev-near-duplicates-demo.csv` (4 realistic typos/variants + 1 false positive) to verify and demonstrate Jev ranking, confirmation, and rollback end-to-end.

## Hosting and cost

Hosted on AWS Lightsail (`us-east-2`, Ubuntu 24.04, 2 GB RAM) with PostgreSQL 16 on a persistent Docker volume and Caddy serving HTTPS on `https://ledger.wiycs.org`. The published Lightsail bundle is **$12/month** plus minimal pay-per-token Jev API usage. If 1,000 people used it simultaneously tomorrow, globally serialized write locks (`pg_advisory_xact_lock`), unpaginated full-catalog API payloads, and the single-host app + database layout would break first.

## If I had one more week

1. **Wire the Rules editor to versioned backend configs** so non-engineers can tune source weights and screening ranges without code changes.
2. **Broaden near-duplicate blocking beyond exact house numbers** (e.g., transposed house numbers with matching ZIP and physical specs) backed by a labeled evaluation set.
3. **Production hardening:** Add authentication, Alembic database migrations, and automated off-instance PostgreSQL backups.
