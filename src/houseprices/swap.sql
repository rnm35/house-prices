-- Put the tables built by a load in use, in one transaction: the site sees old or new, never half.

-- Streets, which the API holds in memory to match searches by street and town: under a million
-- of them, not 16 million homes. The town comes before the postcode district, so "dene terrace
-- durham" matches as typed.
drop table if exists streets_next;
create table streets_next as
select street, outward, count(*) as homes,
       -- The district of the latest sale: older ones can use old names, such as Easington.
       street || ' ' || coalesce((array_agg(district order by last_date desc nulls last))[1], '')
           || ' ' || outward as words
from homes_next where street is not null group by street, outward;
-- A search looks up the homes on a few streets. The index holds what it shows of them, so the
-- homes themselves, spread through the table, are not read.
create index if not exists homes_next_street on homes_next (outward, street)
    include (id, saon, paon, postcode, type);
analyze streets_next;

drop table if exists homes, recent_sales, about, streets cascade;

alter table homes_next rename to homes;
alter table recent_sales_next rename to recent_sales;
alter table about_next rename to about;
alter table streets_next rename to streets;
alter index homes_next_street rename to homes_street;

alter table homes rename constraint homes_next_pkey to homes_pkey;
alter table homes rename constraint homes_next_home_key to homes_home_key;
alter sequence homes_next_id_seq rename to homes_id_seq;
alter index homes_next_postcode rename to homes_postcode;
alter table recent_sales rename constraint recent_sales_next_pkey to recent_sales_pkey;
alter index recent_sales_next_place rename to recent_sales_place;
alter index recent_sales_next_type rename to recent_sales_type;
alter table about rename constraint about_next_pkey to about_pkey;
