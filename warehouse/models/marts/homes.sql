-- One row per home, with its most recent sale.
select
    home_key,
    count(*) as times_sold,
    min(date) as first_sold_on,
    max(date) as last_sold_on,
    arg_max(price, (date, id)) as last_price,
    arg_max(type, (date, id)) as type
from {{ ref('home_sales') }}
where home_key is not null
group by home_key
