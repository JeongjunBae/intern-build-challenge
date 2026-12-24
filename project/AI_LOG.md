# AI Log

## Tools I used

- **ChatGPT / Codex:** Built the initial draft and implemented the FastAPI backend, React/TypeScript frontend, Jev near-duplicate matching and import rollback, Docker Compose stack, and Terraform AWS Lightsail configuration.
- **Gemini:** Reviewed the project against the Track 3 rubric, advised on AWS vs. Vercel hosting, CI/CD, and where TypeSafe Jev belongs in the pipeline, and generated the near-duplicate walkthrough dataset (`data/jev-near-duplicates-demo.csv`) and final documentation updates.
- **TypeSafe Jev (`jev-latest` / System One API):** Used inside the application itself to return calibrated yes/no (`Noul`) probabilities for near-duplicate address pairs sent to human review.

## Three prompts that mattered

1. **Inspecting the seed CSV before designing the schema:** Asking AI to analyze `messy-properties.csv` surfaced reused property IDs (`P118`, etc.) across completely different addresses and showed exact duplicate address groups. That prevented me from keying properties on `id` and drove the normalized `(address, city, state)` identity design.
2. **Challenging my initial reconciliation rules:** Asking for feedback on my first column analysis exposed why picking the cheapest listing price breaks on outliers like `$12` vs. `$144,000`. I switched to field-group source weights, weighted mode/median, and structured review tags explaining every conflict.
3. **Scoping where Jev actually belongs:** Asking whether Jev should infer missing beds/baths or clear issues clarified the line between data reconciliation and guessing. Instead of letting AI invent missing bedrooms, I scoped Jev strictly to probabilistic near-duplicate ranking with mandatory human confirmation.

## Where the AI was wrong

An AI-authored integration test asserted that importing the 187 messy observations should produce 124 unique properties, while the normalizer produced 120. Checking the actual address groups by hand revealed four legitimate matches between spelled-out and abbreviated street suffixes (`Birch Avenue/Ave`, `Ash Drive/Dr`, `Magnolia Street/St`, and `Sycamore Street/St`). I updated the test expectation to 120 and added explicit tests for equivalent street suffixes and distinct unit numbers.

## How I verified the work

- Checked real rows in `messy-properties.csv` by hand (including reused `P118` IDs and `9678 Magnolia Ct` having three `$144,000` prices against one `$1,200` outlier).
- Ran 20 automated `pytest` tests covering normalization, unit preservation, source weighting, weighted median ties, outlier exclusion, cumulative imports, source-provenance overrides, stale review locking, Jev near-duplicate matching, confirmed aliases, and import rollback.
- Built the production TypeScript bundle (`npm run build`) and tested desktop and mobile layouts in Chromium.
- Verified PostgreSQL persistence in Docker by editing/approving records, recreating containers, and confirming decisions and audit logs survived.
- Validated Terraform (`terraform validate`), deployed to AWS Lightsail with Caddy HTTPS at `https://ledger.wiycs.org`, and tested Jev duplicate scanning against `data/jev-near-duplicates-demo.csv` (4 true duplicates + 1 false positive).

## What I did without AI

I chose Track 3, analyzed the raw CSV columns up front, defined the product direction (source-weighted reconciliation, explainable review tags, cumulative imports, AWS Lightsail hosting on my custom domain `ledger.wiycs.org`), and made the judgment calls on what to cut and where human confirmation is required. Based on this experience, I would not trust AI unsupervised on silent data mutations, test expectations that haven't been checked against real data, or production database changes.

## Full history

- **ChatGPT / Codex:** [Shared conversation history](https://chatgpt.com/s/cx_6b2cab24a41881919e5e1dd233967787)
- **Gemini (review & walkthrough prep):** Shared alongside the submission.
