-- Rebuilt on every load. The FACTS marker below becomes one column per numeric model input.
create extension if not exists postgis;
create extension if not exists pg_trgm;

drop table if exists homes, recent_sales, about;

create table about (key text primary key, value text not null);

-- Kept across loads: how many pages were loaded and estimates looked at each day. Nothing else.
create table if not exists visits (
    day date not null,
    kind text not null,
    count bigint not null,
    primary key (day, kind)
);

create table homes (
    id bigint generated always as identity primary key,
    home text not null unique,
    postcode text not null,
    type text not null,
    tenure text,
    paon text,
    saon text,
    street text,
    district text,
    county text,
    outward text,
    sector text,
    place geometry(Point, 27700),
    last_date date,
    {FACTS}  -- includes east and north
);

create table recent_sales (
    id text primary key,
    price integer not null,
    date date not null,
    postcode text not null,
    type text not null,
    tenure text,
    paon text,
    saon text,
    street text,
    district text,
    county text,
    new text,
    east double precision,
    north double precision,
    place geometry(Point, 27700)
);

create index on homes (replace(postcode, ' ', ''));
create index on homes using gin ((coalesce(paon, '') || ' ' || coalesce(street, '')) gin_trgm_ops);
create index on recent_sales using gist (place);
create index on recent_sales (type, date);
