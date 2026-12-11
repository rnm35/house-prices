-- Every sale as it stands today: the complete file with the monthly changes applied.
with untouched as (
    select *
    from {{ source('raw', 'full_sales') }} as f
    where not exists (select 1 from {{ ref('stg_latest_changes') }} as ch where ch.id = f.id)
),

current_sales as (
    select * from untouched
    union all
    select * from {{ ref('stg_latest_changes') }} where status <> 'D'
)

select
    id,
    cast(price as bigint) as price,
    cast(cast(date as timestamp) as date) as date,
    nullif(postcode, '') as postcode,
    type,
    new,
    tenure,
    coalesce(paon, '') as paon,
    coalesce(saon, '') as saon,
    coalesce(street, '') as street,
    locality,
    town,
    district,
    county,
    category,
    released
from current_sales
