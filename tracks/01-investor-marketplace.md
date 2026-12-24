# Track 1: Investor Marketplace

## The situation

Maya is a real estate investor. She buys houses to renovate and resell, and some to hold and rent.

Every week, about 40 property listings land in her inbox. Most are not worth her time. A few are good deals. She has 10 minutes between meetings to decide which 3 deserve a closer look.

Today she does this in a spreadsheet. It is slow, and she has missed good deals because the numbers were buried.

## Your job

Build something that helps Maya pick her 3.

That is the whole brief. What the product looks like is your decision.

## Starting data

[`data/properties.json`](../project/data/properties.json) and [`data/properties.csv`](../project/data/properties.csv) contain 30 synthetic listings. Fields include price, estimated value after repair (ARV), repair estimate, rent estimate, beds, baths, square footage, city, and days listed.

Use it, extend it, or generate your own. If you change the data, say why in your decision log.

## Concepts you will need to grasp

You do not need a real estate background. You do need to research and get these roughly right:

- What makes a deal good for a renovate-and-resell investor versus a buy-and-rent investor. They are not the same.
- At least two return measures, computed correctly, with assumptions visible. Examples: spread between price plus repairs and ARV, rental yield, cap rate, cash-on-cash return.
- Why a single score with no explanation is not trustworthy.

State your formulas and assumptions in the product or the README. We will check the math. So will Maya.

## The floor for this track

- Maya can see the listings and narrow them down fast.
- Maya can open one listing and understand, in under a minute, whether it is a good deal and why.
- Maya can save or shortlist properties, and the shortlist persists.
- Your return calculations are tested.

## Open questions we deliberately did not answer

- How should deals be ranked, and how do you explain the ranking?
- What does Maya need to compare side by side?
- What happens when the data is wrong or incomplete?
- What would make her trust this enough to act on it?

Decide. Document the decision. Move on.

## Ideas if you want to go further

Not required. Not a checklist. Pick what shows your judgment:

- Saved searches with alerts.
- Side-by-side comparison of shortlisted deals.
- Sensitivity view: what if repairs cost 20 percent more?
- An admin view to add or edit listings.
- AI-generated deal summaries that a human can verify against the numbers.

## What great looks like

Maya opens it, and within 30 seconds she knows where to look first. Every number can be traced to an assumption. The ranking explains itself. It works on her phone in a parking lot.
