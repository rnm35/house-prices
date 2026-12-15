-- What "Ask the data" may read: a view and two small tables in their own schema, read by the
-- `asker` login, which can read nothing else and change nothing. Run after each load: the view
-- depends on recent_sales, which a load replaces, and the small tables are worked out from it.

create schema if not exists ask;

-- Sales of homes in the two years the site's facts end with, one row each.
create or replace view ask.sales as
select price, date, type, tenure, new = 'Y' as new_build, saon, paon, street, postcode,
       split_part(postcode, ' ', 1) as outward, district, county, east, north
from public.recent_sales;

-- Each local authority district, with its middle on the map, for "near X" questions.
drop table if exists ask.districts;
create table ask.districts as
select district, county, count(*)::integer as sales,
       percentile_cont(0.5) within group (order by price)::integer as median_price,
       round(avg(east))::integer as east, round(avg(north))::integer as north
from public.recent_sales
where east is not null
group by district, county;

-- Each postcode district (the first half of a postcode, such as DH1), with its middle on the map:
-- one town, or part of a city.
drop table if exists ask.outwards;
create table ask.outwards as
select split_part(postcode, ' ', 1) as outward,
       mode() within group (order by district) as district,
       count(*)::integer as sales,
       percentile_cont(0.5) within group (order by price)::integer as median_price,
       round(avg(east))::integer as east, round(avg(north))::integer as north
from public.recent_sales
where east is not null
group by 1;

-- Questions asked and listings read each day, across all visitors, to keep within a daily limit.
create table if not exists public.ai_usage (day date primary key, used integer not null);

do $$ begin
    if exists (select from pg_roles where rolname = 'asker') then
        -- Each session of the login starts read-only, gives up on a query after 8 seconds and
        -- sees only this schema. The API's database tests check these hold.
        alter role asker set default_transaction_read_only = on;
        alter role asker set statement_timeout = '8s';
        alter role asker set search_path = ask;
        grant usage on schema ask to asker;
        grant select on all tables in schema ask to asker;
    end if;
    if exists (select from pg_roles where rolname = 'reader') then
        grant select, insert, update on public.ai_usage to reader;
    end if;
end $$;
