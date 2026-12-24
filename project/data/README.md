# Seed Data

All data in this folder is synthetic. Addresses, prices, and estimates are invented for this challenge. Do not treat any of it as real market data.

## Files

- `properties.json` and `properties.csv`: 30 clean listings. Same data, two formats.
- `messy-properties.csv`: 187 records for Track 3, with duplicates, inconsistent city names, bad or missing ZIP codes, missing beds and baths, price and square-footage outliers, mixed date formats, and inconsistent casing.
- `jev-near-duplicates-demo.csv`: 5 synthetic walkthrough records illustrating near-duplicate cases deterministic address normalization cannot resolve (street spelling typo, transposed letters, conflicting street suffix, directional prefix, plus a near-identical street false positive that should be kept separate).

## Fields

| Field | Meaning |
| --- | --- |
| `id` | Property identifier in the clean set. In the messy set it is unreliable on purpose. |
| `address`, `city`, `state`, `zip` | Property location. Synthetic. |
| `property_type` | Single Family, Duplex, or Townhouse. |
| `beds`, `baths`, `sqft`, `year_built`, `lot_sqft` | Physical attributes. |
| `list_price` | Asking price in dollars. |
| `arv_estimate` | Estimated value after repair, in dollars. An estimate, not a fact. |
| `repair_estimate` | Estimated repair cost in dollars. An estimate, not a fact. |
| `rent_estimate_monthly` | Estimated monthly rent in dollars. An estimate, not a fact. |
| `days_listed` | Days on the market. |
| `status` | New, Active, or Pending. |
| `source` | Where the record came from. |
| `record_id`, `listed_date` | Messy set only. Record identifier and listing date, in mixed formats. |

## Using the data

Use it as is, extend it, or generate your own. If you generate your own, explain how in your decision log. If your product depends on estimates like ARV or rent, show the user that they are estimates and let them change the assumptions.
