-- The newest word on each sale that a monthly file has mentioned.
select *
from {{ source('raw', 'changes') }}
qualify row_number() over (partition by id order by released desc) = 1
