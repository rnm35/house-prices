import type { AskAnswer, ListingReading } from './api'

// Real answers from the AI test runs of December 2026 (results/eval_ask.json and
// results/eval_listings.json), copied unchanged, so the AI features can be shown without asking
// the model: they cost nothing and still show once the day's uses are gone.

export const SAVED_WHEN = 'December 2026'

export const SAVED_QUESTION = 'Where near Durham can I buy a semi under £200k?'

export const SAVED_ANSWER: AskAnswer = {
  answer:
    "Within 10 km of central Durham (DH1), 1,670 semi-detached homes sold for under £200k between June 2024 and May 2026, with a median price of £140,000.\n\nThe postcode districts with the most such sales:\n- DH6 (County Durham): 335 sales, median £124,950\n- DH7 (County Durham): 310 sales, median £125,000\n- DH1 (Durham city): 238 sales, median £162,250\n- DH5 (Sunderland): 200 sales, median £148,750\n- DH4 (Sunderland): 186 sales, median £143,500\n\nDH6 and DH7 are the cheapest. DH1 is the closest to the city but costs more.\n\nThese are prices paid, not asking prices. I've used straight-line distance from each district's middle, so the 10 km radius is approximate.",
  queries: [
    {
      sql: "with c as (select east, north from outwards where outward = 'DH1')\nselect s.outward, s.district, count(*) as semis_under_200k,\n round(percentile_cont(0.5) within group (order by s.price)) as median_price\nfrom sales s, c\nwhere s.type = 'S' and s.price < 200000\n and s.east is not null and s.north is not null\n and sqrt((s.east - c.east)^2 + (s.north - c.north)^2) <= 10000\ngroup by s.outward, s.district\norder by semis_under_200k desc\nlimit 50",
      columns: ['outward', 'district', 'semis_under_200k', 'median_price'],
      rows: [
        ['DH6', 'COUNTY DURHAM', 335, 124950],
        ['DH7', 'COUNTY DURHAM', 310, 125000],
        ['DH1', 'COUNTY DURHAM', 238, 162250],
        ['DH5', 'SUNDERLAND', 200, 148750],
        ['DH4', 'SUNDERLAND', 186, 143500],
        ['DL16', 'COUNTY DURHAM', 140, 140000],
        ['DH2', 'COUNTY DURHAM', 125, 152000],
        ['DH3', 'COUNTY DURHAM', 78, 158750],
        ['DH4', 'COUNTY DURHAM', 35, 152500],
        ['DL17', 'COUNTY DURHAM', 23, 95000],
      ],
      more: false,
      problem: null,
    },
    {
      sql: "with c as (select east, north from outwards where outward = 'DH1')\nselect count(*) as semis_under_200k,\n round(percentile_cont(0.5) within group (order by s.price)) as median_price\nfrom sales s, c\nwhere s.type = 'S' and s.price < 200000\n and s.east is not null and s.north is not null\n and sqrt((s.east - c.east)^2 + (s.north - c.north)^2) <= 10000",
      columns: ['semis_under_200k', 'median_price'],
      rows: [[1670, 140000]],
      more: false,
      problem: null,
    },
  ],
  answered: true,
}

/** One of the made-up test listings (evals/listings.json, number 2). */
export const SAVED_LISTING =
  'Offered to the market with a sitting tenant in place, this deceptively spacious three-bedroom ground floor flat on the charming Larchmere Road, East Suffolk, presents a rare opportunity to secure a foothold in this highly sought-after locale. Available on a shared ownership basis, the asking price of £78,000 represents a 40% share of the property, with rent payable on the remaining 60%, offering an accessible route into the market for the discerning purchaser. Internally, the accommodation briefly comprises three well-proportioned bedrooms arranged on a single level, with the convenience of ground floor living throughout. The property is held on a leasehold basis with 61 years remaining on the lease, under the 85-year mark, which purchasers should note. Reassuringly, the ground rent is a mere peppercorn. Nestled within easy reach of the picturesque East Suffolk countryside and local amenities, this well-situated home is sure to attract considerable interest. Early viewing is highly recommended to fully appreciate everything this delightful property has to offer. Contact our friendly sales team today to arrange your appointment and avoid disappointment.'

export const SAVED_READING: ListingReading = {
  details: {
    address: 'Larchmere Road, East Suffolk',
    postcode: null,
    type: 'F',
    tenure: 'L',
    bedrooms: 3,
    askingPrice: 78000,
    floorAreaSqm: null,
    leaseYearsLeft: 61,
  },
  flags: [
    {
      flag: 'short_lease',
      quote: 'The property is held on a leasehold basis with 61 years remaining on the lease, under the 85-year mark',
    },
    {
      flag: 'shared_ownership',
      quote:
        'Available on a shared ownership basis, the asking price of £78,000 represents a 40% share of the property',
    },
    {
      flag: 'sitting_tenant',
      quote: 'Offered to the market with a sitting tenant in place',
    },
  ],
  home: null,
}
