-- Ordinary sales of one home. Drops repossessions, bulk sales, non-homes and nominal prices.
-- Must match `ordinary_sales` in src/houseprices/sales.py; a test checks that it does.
select
    id, price, date, postcode, type, new, tenure, paon, saon, street, district, county,
    cast(date_trunc('month', date) as date) as sold_month,
    cast(date_trunc('quarter', date) as date) as sold_quarter,
    regexp_extract(postcode, '^[A-Z]+') as area,
    -- Homes without a number or name can't be told apart, so they get no key.
    case when paon <> '' then postcode || '|' || paon || '|' || saon || '|' || street end as home_key
from {{ ref('sales') }}
where category = 'A'
  and type in ('D', 'S', 'T', 'F')
  and postcode is not null
  and price >= 1000
