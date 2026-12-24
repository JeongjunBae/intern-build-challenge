# Track 3: Messy Property Data

## The situation

A property company gets listing data from five sources. County records, partner feeds, agent spreadsheets, a legacy system, and manual entry.

The same house shows up three times with three different prices. City names are spelled four ways. ZIP codes are missing or wrong. Some square footage values are clearly typos. Nobody trusts the data, so every team keeps its own spreadsheet, and every meeting starts with an argument about whose numbers are right.

## Your job

Build something that takes messy property data in and produces data people can trust, with a clear record of what was fixed, what was flagged, and what a human still needs to decide.

That is the whole brief. What the product looks like is your decision.

## Starting data

[`data/messy-properties.csv`](../project/data/messy-properties.csv) contains about 200 synthetic records with the problems described above: duplicates, inconsistent city names, bad or missing ZIP codes, missing beds and baths, price and square-footage outliers, mixed date formats, and inconsistent casing.

[`data/properties.csv`](../project/data/properties.csv) is a clean 30-record set if you want a reference for what "good" looks like.

Do not hand-clean the messy file and submit the result. Build the system that cleans it. We may run your system on data you have not seen.

## Concepts you will need to grasp

- Validation. What makes a record invalid versus merely suspicious? A missing ZIP is not the same as a price of $12.
- Deduplication. When are two records the same house? What if they disagree on price? Which source wins, and why?
- Human review. Some decisions should not be automated. Design the queue a human works through.
- Auditability. Every change to a record should be explainable later. Who or what changed it, from what, to what, and why.

## The floor for this track

- The messy file can be imported through the product, not by editing code.
- The product reports what it found: counts by problem type, before and after.
- Duplicates are detected and handled by a rule you can explain.
- Records that need a human decision land in a review queue. A human can approve, reject, or edit, and it persists.
- Clean data can be exported.
- Your validation or dedupe rules are tested.

## Open questions we deliberately did not answer

- Which problems do you fix automatically, which do you flag, and which do you reject outright?
- When two sources disagree, which one wins? Does it depend on the field?
- What does "data quality" mean as a number a manager can track week to week?
- How do you keep a bad import from corrupting good data?

Decide. Document the decision. Move on.

## Ideas if you want to go further

Not required. Not a checklist. Pick what shows your judgment:

- Data quality score by source, so the company can push back on the worst feed.
- Side-by-side merge view for duplicate records.
- Rules a non-engineer can read and adjust.
- Import history with rollback.
- AI-assisted matching for near-duplicates, with human confirmation.

## What great looks like

A manager imports a new file and, in one screen, knows what arrived, what was fixed automatically, what needs a decision, and whether this source is getting better or worse. Every record can explain its own history.
