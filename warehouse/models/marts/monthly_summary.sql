-- Sales and typical price by month. The last two months are always incomplete.
select
    sold_month,
    type,
    count(*) as sales,
    median(price) as typical_price,
    avg(case when new = 'Y' then 1.0 else 0.0 end) as share_new
from {{ ref('home_sales') }}
group by sold_month, type
