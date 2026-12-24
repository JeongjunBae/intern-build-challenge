# Property Ledger

A property data reconciliation tool for teams receiving overlapping, inconsistent listing feeds. Upload CSV files, reconcile each property's evidence, review uncertain values, and export a usable catalog.

- **Track 3 — Messy Property Data**
- **Live demo** [Property Ledger](https://ledger.wiycs.org)
- **Walkthrough — pending recording**

The original challenge instructions are in [CHALLENGE.md](CHALLENGE.md). The supplied data is synthetic.

## What it does

1. Open the catalog with 30 properties preloaded from `data/properties.csv`. Upload a compatible UTF-8 CSV or select **Import messy sample** to add the 187 supplied observations.
2. Inspect the import report, including counts of issues before and after reconciliation.
3. Hover over a record count to see the matched source IDs and original addresses. Click it to compare the original observations with the canonical values.
4. Review flagged records. Approve the property, correct fields directly, or select source values in the comparison dialog. A rejection excludes the property from exports. The original observations and reviewer decisions are recorded in the audit history.
5. Export all accepted and provisional canonical records as a CSV with structured tags. **Ready export** limits the output to ready and human-approved properties.
6. Upload a subsequent CSV. Its new observations reconcile against the existing catalog. An identical file or source observation is recognized, and prior reviewer overrides are retained.
7. In **Review queue**, select **Scan for duplicates** to compare similar streets within the same city, state, house number, and unit. Add `JEV_API_KEY` to the backend Compose environment through `.env` to rank candidates with TypeSafe Jev. Street similarity supplies the ranking when Jev scores are unavailable. The comparison lets a reviewer keep the listings separate or choose the primary address and confirm a merge. Confirmed address variants resolve to that property on later uploads, and rolling back supporting evidence reopens the match.

## Reconciliation rules

The property identity is the normalized address, city and state. Street suffixes, capitalization, whitespace, and known city aliases are normalized. Apartment or unit identifiers remain part of the address. Original property and record IDs are retained as evidence. A source row without usable identity is quarantined and can be inspected from the import history.

Each known field is validated individually. Recognized currency and square-footage formatting, ZIP+4 and date formats are normalized. Hard-invalid values are omitted from voting; missing values remain unknown unless another matched observation supplies evidence. Suspicious prices and areas retain their original values and are flagged. They are eligible to vote if there is no plausible value from any source.

Each source has one vote per property field. Its latest eligible import provides the candidate. If that import contains multiple values for the same source, a weighted mode or median with equal input weights selects a representative. Source reliability weights are illustrative field-specific assumptions:

| Source | Physical attributes | Listing information | Estimates |
| --- | ---: | ---: | ---: |
| County records | 3 | 1 | 1 |
| Partner feed | 2 | 3 | 2 |
| Agent spreadsheet | 2 | 3 | 3 |
| Legacy system | 1 | 1 | 1 |
| Manual entry / unknown | 1 | 1 | 1 |

- Weighted mode selects the observed value with the highest combined voting weight for categorical and discrete attributes.
- Weighted median selects an observed numerical value at the midpoint of accumulated voting weight. On an exact tie, the previous candidate is preferred when it is among the tied choices; otherwise a stable ordering decides provisionally.
- The selected-value support displayed for each field is its share of effective voting weight. It measures agreement in supplied evidence rather than calibrated probability of correctness.
- The strongest review issue for each field appears in the catalog. The details retain the supporting explanation and candidate values. Recovered values and reviewer overrides receive informational tags.
- Slash month-first and dash day-first date conventions are assumed. Listing dates describe source-specific events and are kept as evidence without a review flag. The screening thresholds and field definitions are in [rules.py](backend/app/rules.py).

For example, the observations for 9678 Magnolia Ct include a $1,200 outlier alongside several $144,000 prices. The reconciled price is $144,000 with a **Suspicious** tag. The property details show the reported prices and voting weights.

## Architecture

```mermaid
flowchart LR
    A[React + TypeScript] -->|HTTP| B[FastAPI]
    B --> C[Normalize / validate]
    C --> D[Address matching]
    D --> E[Weighted field reconciliation]
    E --> F[(PostgreSQL)]
    B --> F
```

Python/FastAPI and SQLAlchemy implement the ingestion, reconciliation, reporting and review transactions. React, TypeScript and Vite provide the responsive front end. A single production container serves the built frontend and API. PostgreSQL is deployed with a persistent Docker volume, while local development defaults to SQLite. Database-level locking serializes import and review writes; version checking prevents accepting a stale review. Each import preserves source observations and the canonical change history in a single transaction.

## Running locally

Use Python 3.12, Node.js 22 or later, and npm. Run these commands from `project/`.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements-dev.txt
npm --prefix frontend ci
npm --prefix frontend run build
python -m uvicorn app.main:app --app-dir backend --port 8000
```

Open [localhost:8000](http://127.0.0.1:8000). The default SQLite file in `data/property-ledger.sqlite3` persists across server restarts. For frontend hot reload, run `npm --prefix frontend run dev` in another terminal and use the URL printed by Vite. Its development proxy forwards API requests to port 8000.

To run the PostgreSQL deployment configuration locally, use a Docker-compatible runtime:

```bash
cp .env.example .env
# Set POSTGRES_PASSWORD to a random hex password, e.g. openssl rand -hex 32
# Keep APP_PORT=8000 or choose an unused host port.
docker compose up -d --build --wait
```

The [.env.example](.env.example) lists the Compose settings. Compose constructs `DATABASE_URL` from the PostgreSQL credentials and connects through the internal network. For direct FastAPI development, set `DATABASE_URL` in the shell to override the default SQLite database.

After changing application code, run `docker compose up -d --build --wait app` from `project/` to rebuild the app image and reuse the existing database volume.

## AWS deployment

Terraform defines an Ubuntu Lightsail 2 GB instance, static IPv4 address, imported SSH key and limited firewall rules. The deployment script transfers the application and starts it with Docker Compose, retaining the PostgreSQL volume and password on subsequent releases. The published 2 GB Linux plan with IPv4 is $12/month before credits and optional extras. [AWS Lightsail pricing](https://aws.amazon.com/lightsail/pricing/)

The demo runs in `us-east-2` and serves HTTPS at `ledger.wiycs.org` and on its Lightsail static IP. Caddy manages the certificates and redirects HTTP. See [the deployment instructions](infra/README.md).

## Tests and verification

```bash
source .venv/bin/activate
python -m pytest -q backend
npm --prefix frontend run build
terraform -chdir=infra init -backend=false
terraform -chdir=infra validate
```

Automated tests (20 passing `pytest` cases) cover normalization, address and unit matching, source weighting, issue priority, cumulative imports, reviewer overrides with source provenance, stale decisions, CSV export, Jev-assisted near-duplicate matching, confirmed aliases, and import rollback. Importing the 187 messy observations into the 30-property baseline produces 120 properties backed by 217 observations (90 created, 30 updated). The app was verified in Chromium on desktop and mobile and with PostgreSQL in Docker, including recreating containers to confirm persisted reviews and audit records.

## Decisions and AI usage

- [Decision log](DECISION_LOG.md)
- [AI usage log](AI_LOG.md)
- [Submission checklist](../templates/SUBMISSION.md)
