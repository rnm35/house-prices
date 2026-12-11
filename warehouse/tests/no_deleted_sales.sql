{{ config(meta={"dagster": {"ref": {"name": "sales"}}}) }}
-- A sale the Land Registry has deleted must not come back.
select s.id
from {{ ref('sales') }} as s
inner join {{ ref('stg_latest_changes') }} as ch on ch.id = s.id
where ch.status = 'D'
