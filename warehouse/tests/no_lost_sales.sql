{{ config(meta={"dagster": {"ref": {"name": "sales"}}}) }}
-- Sales now = complete file + those added since - those deleted since.
with counts as (
    select
        (select count(*) from {{ ref('sales') }}) as now,
        (select count(*) from {{ source('raw', 'full_sales') }}) as at_start,
        (select count(*) from {{ ref('stg_latest_changes') }} as ch
         where ch.status <> 'D' and not exists
            (select 1 from {{ source('raw', 'full_sales') }} as f where f.id = ch.id)) as added,
        (select count(*) from {{ ref('stg_latest_changes') }} as ch
         where ch.status = 'D' and exists
            (select 1 from {{ source('raw', 'full_sales') }} as f where f.id = ch.id)) as deleted
)

select * from counts where now <> at_start + added - deleted
