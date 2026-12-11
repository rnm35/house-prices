-- The newest sale should be within three months of the newest file.
select max(date) as newest_sale, max(released) as newest_file
from {{ ref('sales') }}
having max(date) < max(released) - interval 92 day
