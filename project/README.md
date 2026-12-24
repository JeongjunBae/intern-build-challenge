# Property Ledger

A property data reconciliation tool for teams receiving overlapping, inconsistent listing feeds. Upload CSV files, reconcile each property's evidence, review uncertain values, and export a usable catalog.

- **Track 3 — Messy Property Data**
- **Live URL — pending AWS deployment**
- **Walkthrough — pending recording**

The original challenge instructions are in [CHALLENGE.md](CHALLENGE.md). The supplied data is synthetic.

## What it does

1. Upload any compatible UTF-8 CSV or select **Load sample data** to import the supplied 187 observations.
2. Inspect the import report, including counts of issues before and after reconciliation.
3. Browse the canonical catalog. Hover over multi-record cells to view contributing source records, or open a property to inspect each field's voting evidence.
4. Review flagged records. Approve the selected values, edit and approve individual fields, or reject a property. The original records and audit history remain available.
5. Export all accepted and provisional canonical records as a CSV with structured tags. **Ready export** limits the output to ready and human-approved properties.
6. Upload a subsequent CSV. Its new observations reconcile against the existing catalog. An identical file or source observation is recognized, and prior reviewer overrides are retained.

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
- Differences, ties, suspicious values, unresolved missing values and ambiguous date formats produce review tags. Tags explain the issue, affected field, original alternatives, selected value and severity. Recovered values also receive informational tags.
- Slash month-first and dash day-first date conventions are assumed; ambiguous dates are flagged. The screening thresholds and field definitions are in [rules.py](backend/app/rules.py).

For example, four inputs for 9678 Magnolia Ct contain three prices of $144,000 and one $1,200 outlier. The reconciled price is $144,000 with a conflict tag. The source records and voting weights appear in its field details.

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

Prerequisites: Python 3.12, Node.js 22 or later, and npm.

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

The `DATABASE_URL` environment variable selects the database. The Compose configuration generates it from the PostgreSQL service credentials in `.env`.

## AWS deployment

Terraform defines an Ubuntu Lightsail 2 GB instance, static IPv4 address, imported SSH key and limited firewall rules. The deployment script transfers the application and starts it with Docker Compose, retaining the PostgreSQL volume and password on subsequent releases. The published 2 GB Linux plan with IPv4 is $12/month before credits and optional extras. [AWS Lightsail pricing](https://aws.amazon.com/lightsail/pricing/)

See [the deployment instructions](infra/README.md). The infrastructure configuration has been validated locally. AWS provisioning and public URL verification are pending.

## Tests and verification

```bash
source .venv/bin/activate
python -m pytest -q backend
npm --prefix frontend run build
terraform -chdir=infra init -backend=false
terraform -chdir=infra validate
```

Automated tests cover normalization, address and unit matching, source weighting, median ties, screening flags, real seed import, repeated uploads, later reconciliation, invalid data, persistent human review, stale decisions and CSV export. The seed import yields 120 canonical properties from 187 observations (67 merged extra observations). The app was also exercised in a real Chromium browser and with PostgreSQL in Docker, including recreating both containers and verifying saved reviews and audit records.

## Known limitations

- Source weights, supported categories and screening thresholds are assumptions for the synthetic dataset. They need calibration against verified observations before production use.
- Address matching is deterministic. Different addresses with similar listing details remain separate; fuzzy matches and cross-address merge review are future extensions.
- A reviewer may edit non-identity fields. Correct an unusable address in the source file and import it again. Rejected properties remain excluded from export until a reviewer approves them.
- Explicit reviewer overrides are retained across imports and new uncertainty may reopen the review queue.
- The demo has a shared public catalog and uses synthetic data. A production environment would require authentication, HTTPS, access controls, backups, and database migrations.
- The Docker volume persists across app redeploys and container recreation on the same server. Instance deletion/replacement requires a backup and restore.
- Current reconciliation rules are deterministic. Jev-assisted review is an optional follow-up.

## Decisions and AI usage

- [Decision log (draft)](DECISION_LOG.md)
- [AI usage log (draft)](AI_LOG.md)
- [Submission checklist](templates/SUBMISSION.md)
