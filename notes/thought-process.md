# Column Analysis

record_id: unique
id: not unique.
city: can be easily sanitized then standardized
state: so far, it follows the two-characters format
zip: some fields have extensions
property_type: seems 3 available options: Single Family | Townhouse | Duplex
beds: has missing fields. int
baths: has missing fields. float
year_built: so far, it follows the yyyy format
lot_sqft: so far, it is well formatted
list_price: can be easily sanitized. Some 'manual entry' record has 9999999 value. Some field has unbelivably small value (e.g. 12)
arv_estimate: so far, it is well formatted
repair_estimate: so far, it is well formatted
rent_estimate_monthly: so far, it is well formatted
days_listed: so far, it is well formatted
status: seems 3 available options: Active | New | Pending
source: County records | partner feeds | agent spreadsheets | a legacy system | manual entry
listed_date: can be easily standardized

---

# Thought process

County records, partner feeds, agent spreadsheets, a legacy system, and manual entry.

> Which one should I prioritize? Or should I create a new 'standard' format?

ZIP codes are missing or wrong.

> Zip code can be inferred by existing data

Records can have tags.

record_id could be unique or not
record can have missing field or not
Some missing fields are easily inferred.

beds and baths are usally better to down-advertise with 'need-check' label (because it is safe to down-advertise)

If there are multiple record_id with different id, the cheapest id has the priority.

we could notify caution based on 'list_price and rent_estimate_monthly difference'

---

# Going Further

If there is not enough evidence for inferring missing 'sqft', is it okay to estimate it by bath, bedroom, and Townhouse?

Zip code can be inferred by or google API

Missing data can be inferred by JEV(https://typesafe.ai/blog/introducing-system-one-models-and-jev)
