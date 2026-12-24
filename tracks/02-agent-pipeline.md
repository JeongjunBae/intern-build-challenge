# Track 2: Agent Deal Pipeline

## The situation

Daniel is a real estate agent who works with investors. At any time he has about 30 live deals.

Each deal moves through stages. A homeowner lead comes in. Daniel evaluates the house. He makes an offer. The seller accepts or negotiates. Contracts get signed. The deal closes, or it falls apart.

Today Daniel tracks this in a spreadsheet, text messages, and sticky notes. Deals slip. Follow-ups get missed. His manager, Priya, cannot see where anything stands without asking him.

## Your job

Build something that keeps Daniel's deals from slipping, and lets Priya see the pipeline without a status meeting.

That is the whole brief. What the product looks like is your decision.

## Starting data

[`data/properties.json`](../project/data/properties.json) has 30 synthetic properties you can turn into deals. Invent the sellers, stages, dates, and notes. Make the data realistic enough that the product has something true to show. A pipeline where every deal is healthy proves nothing. Include stale deals, overdue follow-ups, and a few that fell apart.

## Concepts you will need to grasp

You do not need a real estate background. You do need to think clearly about:

- Stages and transitions. What moves a deal forward? What can move it backward? What ends it?
- Time. Due dates, stale deals, follow-up cadence. A deal with no activity for 10 days is a different problem from a deal closing tomorrow.
- Roles. Daniel sees his deals. Priya sees everyone's. What else differs?
- History. When Priya asks "what happened on this deal," the product should answer without Daniel.

## The floor for this track

- Daniel can see all his deals, organized by stage.
- Daniel can move a deal forward, add a note, and set a next step with a date. It persists.
- Deals that need attention are visibly different from deals that do not.
- Priya can see the overall pipeline: counts and value by stage, and where deals are stuck.
- Your stage-transition or staleness rules are tested.

## Open questions we deliberately did not answer

- What are the stages, exactly? Defend your list.
- When is a deal "stale," and does that depend on the stage?
- What should Daniel see first when he opens this in the morning?
- What does Priya actually need: a dashboard, alerts, or something else?

Decide. Document the decision. Move on.

## Ideas if you want to go further

Not required. Not a checklist. Pick what shows your judgment:

- A morning brief: today's follow-ups, overdue items, deals closing this week.
- Conversion rates between stages, and average days in stage.
- Activity timeline per deal.
- Search and filters that a busy agent would actually use.
- AI-drafted follow-up messages that Daniel reviews before sending.

## What great looks like

Daniel opens it with coffee and knows his day in 30 seconds. Nothing falls through the cracks quietly. Priya stops asking for status updates because the product already answered.
