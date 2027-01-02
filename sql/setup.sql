-- RCTopia website database: member profiles, the admin role, the fleet and the videos.
-- Run once in Supabase: SQL Editor -> New query -> paste this file -> Run.
-- Safe to run again; it only adds what is missing and refreshes the rules.

-- ---------------------------------------------------------------- profiles
-- One row per account, copied from sign-up details. Members can read their own row;
-- admins can read all of them. Members change their details through the account page,
-- which updates their sign-in record; the trigger below keeps this table in step.
create table if not exists public.profiles (
  id           uuid primary key references auth.users (id) on delete cascade,
  email        text,
  display_name text,
  country      text,
  interested   text[] not null default '{}',
  role         text not null default 'member' check (role in ('member', 'admin')),
  confirmed    boolean not null default false,
  created_at   timestamptz not null default now(),
  last_sign_in timestamptz
);

create or replace function public.is_admin() returns boolean
language sql stable security definer set search_path = public as $$
  select exists (select 1 from public.profiles where id = auth.uid() and role = 'admin');
$$;

create or replace function public.sync_profile() returns trigger
language plpgsql security definer set search_path = public as $$
declare md jsonb := coalesce(new.raw_user_meta_data, '{}'::jsonb);
begin
  insert into public.profiles (id, email, display_name, country, interested, confirmed, created_at, last_sign_in)
  values (new.id, new.email, left(md->>'display_name', 60), left(md->>'country', 60),
          coalesce(array(select left(jsonb_array_elements_text(case when jsonb_typeof(md->'interested') = 'array' then md->'interested' else '[]' end), 40)), '{}'),
          new.email_confirmed_at is not null, coalesce(new.created_at, now()), new.last_sign_in_at)
  on conflict (id) do update set
    email = excluded.email, display_name = excluded.display_name, country = excluded.country,
    interested = excluded.interested, confirmed = excluded.confirmed, last_sign_in = excluded.last_sign_in;
  return new;
end $$;

drop trigger if exists on_auth_user_saved on auth.users;
create trigger on_auth_user_saved after insert or update on auth.users
  for each row execute function public.sync_profile();

-- accounts made before this file was run
insert into public.profiles (id, email, confirmed, created_at, last_sign_in)
  select id, email, email_confirmed_at is not null, created_at, last_sign_in_at from auth.users
  on conflict (id) do nothing;
update auth.users set raw_user_meta_data = raw_user_meta_data where id in (select id from public.profiles where display_name is null);

alter table public.profiles enable row level security;
drop policy if exists "read own profile, admins read all" on public.profiles;
create policy "read own profile, admins read all" on public.profiles for select
  using (id = auth.uid() or public.is_admin());
drop policy if exists "admins change roles" on public.profiles;
create policy "admins change roles" on public.profiles for update
  using (public.is_admin()) with check (public.is_admin());
-- only the role column can be changed from the website, and only by an admin
revoke insert, update, delete on public.profiles from anon, authenticated;
grant select on public.profiles to authenticated;
grant update (role) on public.profiles to authenticated;

create or replace function public.keep_one_admin() returns trigger
language plpgsql set search_path = public as $$
begin
  if old.role = 'admin' and new.role <> 'admin' and old.id = auth.uid() then
    raise exception 'You cannot remove your own admin access.';
  end if;
  return new;
end $$;
drop trigger if exists keep_one_admin on public.profiles;
create trigger keep_one_admin before update of role on public.profiles
  for each row execute function public.keep_one_admin();

-- ---------------------------------------------------------------- fleet
create table if not exists public.cars (
  id         text primary key check (id ~ '^[a-z0-9-]{1,40}$'),
  name       text not null check (length(name) between 1 and 40),
  type       text not null default 'crawl' check (type in ('crawl', 'race')),
  status     text not null default 'soon' check (status in ('soon', 'live', 'repair', 'hidden')),
  color      text not null default '#b4532a' check (color ~ '^#[0-9a-fA-F]{6}$'),
  zone       text not null default '',
  blurb      text not null default '' check (length(blurb) <= 400),
  specs      text[] not null default '{}',
  sample     boolean not null default false,
  sort       int not null default 100,
  updated_at timestamptz not null default now()
);

-- ---------------------------------------------------------------- videos
create table if not exists public.videos (
  id         uuid primary key default gen_random_uuid(),
  title      text not null check (length(title) between 1 and 120),
  car        text not null default '',
  length     text not null default '',
  src        text not null default '' check (src = '' or src ~ '^https://'),
  poster     text not null default '' check (poster = '' or poster ~ '^https://'),
  published  boolean not null default true,
  sort       int not null default 100,
  updated_at timestamptz not null default now()
);

alter table public.cars enable row level security;
alter table public.videos enable row level security;
drop policy if exists "anyone sees shown cars" on public.cars;
create policy "anyone sees shown cars" on public.cars for select using (status <> 'hidden' or public.is_admin());
drop policy if exists "admins edit cars" on public.cars;
create policy "admins edit cars" on public.cars for all using (public.is_admin()) with check (public.is_admin());
drop policy if exists "anyone sees published videos" on public.videos;
create policy "anyone sees published videos" on public.videos for select using (published or public.is_admin());
drop policy if exists "admins edit videos" on public.videos;
create policy "admins edit videos" on public.videos for all using (public.is_admin()) with check (public.is_admin());
grant select on public.cars, public.videos to anon, authenticated;
grant insert, update, delete on public.cars, public.videos to authenticated;

-- starting fleet and videos (the same samples as cars.json and videos.json); skipped if already there
insert into public.cars (id, name, type, color, zone, blurb, specs, sample, sort) values
  ('boulder', 'Boulder', 'crawl', '#d9502e', 'Rock garden', 'Our steadiest climber. Big tires, low gearing and a wide stance for first-time drivers.', '{"1:10 scale","4-wheel drive","Low-speed gearing"}', true, 10),
  ('mesa', 'Mesa', 'crawl', '#2f7fb8', 'Rock garden', 'Long wheelbase for steep climbs and ledges.', '{"1:10 scale","4-wheel drive","Long wheelbase"}', true, 20),
  ('ridge', 'Ridge', 'crawl', '#e0a21b', 'Rock garden', 'Short and nimble. Made for tight lines between rocks.', '{"1:10 scale","4-wheel drive","Short wheelbase"}', true, 30),
  ('arroyo', 'Arroyo', 'crawl', '#4f9a4a', 'Creek crossing', 'Sealed electronics and a snorkel look, built for the muddy creek bed.', '{"1:10 scale","4-wheel drive","Water-resistant"}', true, 40),
  ('summit', 'Summit', 'crawl', '#8b5cc7', 'The summit', 'Extra weight low in the wheels to hang on to the steepest face.', '{"1:10 scale","4-wheel drive","Weighted wheels"}', true, 50),
  ('talus', 'Talus', 'crawl', '#c94f7c', 'Rock garden', 'Soft suspension that wraps over loose rock piles.', '{"1:10 scale","4-wheel drive","Soft suspension"}', true, 60),
  ('switchback', 'Switchback', 'crawl', '#1f9c94', 'Trail loop', 'A little quicker, for the winding trail between the rock sections.', '{"1:10 scale","4-wheel drive","Trail gearing"}', true, 70),
  ('scree', 'Scree', 'crawl', '#6b7280', 'Trail loop', 'Light bar and rock lights for the best night-style runs.', '{"1:10 scale","4-wheel drive","Full light kit"}', true, 80),
  ('outcrop', 'Outcrop', 'crawl', '#b7791f', 'The summit', 'Front-heavy and sure-footed on steep descents.', '{"1:10 scale","4-wheel drive","Descent control"}', true, 90),
  ('canyon', 'Canyon', 'crawl', '#a33b2b', 'Creek crossing', 'The all-rounder: goes anywhere on the course.', '{"1:10 scale","4-wheel drive","All-terrain tires"}', true, 100)
on conflict (id) do nothing;

insert into public.videos (title, car, sort)
  select * from (values ('First climb up the summit', 'Summit', 10), ('Creek crossing, start to finish', 'Arroyo', 20), ('A lap of the trail loop', 'Switchback', 30)) v(title, car, sort)
  where not exists (select 1 from public.videos);

-- ---------------------------------------------------------------- make yourself the admin
-- After creating your own account on the website, run this one line (with your email):
--   update public.profiles set role = 'admin' where email = 'you@example.com';
