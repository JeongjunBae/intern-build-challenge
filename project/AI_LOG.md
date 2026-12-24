# AI log (draft for review)

## Tools used

Codex was used to review the challenge, inspect synthetic data, discuss reconciliation policy, implement the application and Terraform configuration, and verify the result. The conversation also explored TypeSafe's Jev model as a possible future integration. Add any other AI tools used by the applicant before submitting.

## Three prompts that mattered

1. Asking which track to choose and why led to checking the supplied data and identifying reused IDs and duplicate address groups.
2. Asking for feedback on the initial thought process exposed the weakness of cheapest-price selection and led to field-specific source weights, weighted mode/median, and tags explaining ambiguous decisions.
3. Selecting FastAPI, TypeScript, PostgreSQL/SQLite, AWS, and cumulative imports shaped the app, persistent review history and Terraform deployment configuration.

## Where AI was wrong

An AI-authored integration test asserted that the supplied 187 observations should yield 124 properties. The normalizer produced 120 instead. Inspection of the actual address groups showed four additional true matches between fully spelled and abbreviated street suffixes: Birch Avenue/Ave, Ash Drive/Dr, Magnolia Street/St, and Sycamore Street/St. The incorrect expectation was fixed and the matching behavior was explicitly tested with equivalent addresses and distinct unit numbers.

## Verification

- Compared the actual input records manually, including inconsistent P118 IDs and three $144,000 prices conflicting with one $1,200 price.
- Ran 8 deterministic logic and API tests covering normalization, source weights, suspicious and missing values, cumulative import, review and export.
- Built the TypeScript production frontend and exercised the deployed-style local site in Chromium on desktop and mobile.
- Ran the Docker stack with PostgreSQL, verified simultaneous identical import requests create one batch, edited a listing, and confirmed saved review and audit history persisted after recreating both containers.
- Initialized the Terraform AWS provider, validated the configuration and checked formatting. AWS deployment is pending.

## Applicant's own work

The applicant selected Track 3, wrote the initial column analysis and thought process, proposed source weighting and explainable tags, and selected cumulative import behavior and AWS hosting. The applicant should complete this section in their own words, including which work was done independently and which AI output they verified personally.

## Full history

Add the exported Codex conversation history or a shared conversation link, plus exports for any additional AI tools, before submission. This file is a draft until those records and the applicant's personal verification notes are included.
