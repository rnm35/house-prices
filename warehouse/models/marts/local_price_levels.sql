-- Typical price by postcode area, home type and quarter, where at least five homes sold.
select area, type, sold_quarter, median(price) as typical_price, count(*) as sales
from {{ ref('home_sales') }}
group by area, type, sold_quarter
having count(*) >= 5
