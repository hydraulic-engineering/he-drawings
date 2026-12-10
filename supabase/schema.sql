-- HE Drawing Agent: run once in Supabase -> SQL Editor -> New query -> Run.
-- The server PC uses the service key (bypasses RLS). Browsers only log in; they cannot read these tables directly.

create table if not exists public.jobs (
  id text primary key,
  job_no text not null,
  material text, thk numeric, notes text,
  status text, question text, options jsonb default '[]', message text, mode text,
  created timestamptz default now(),
  published boolean default false, published_at timestamptz,
  spec jsonb, summary jsonb, parts jsonb, pdf text,
  attachments jsonb not null default '[]'
);
create index if not exists jobs_job_no on public.jobs(job_no);

create table if not exists public.events (
  id bigint generated always as identity primary key,
  job_id text references public.jobs(id) on delete cascade,
  ts timestamptz default now(), kind text, text text
);
create index if not exists events_job on public.events(job_id, id);

create table if not exists public.rules (
  id text primary key, text text not null, scope text default 'general',
  source_job text, active boolean default true, ts timestamptz default now()
);

-- one row per login; role = engineer | shop
create table if not exists public.profiles (
  id uuid primary key references auth.users(id) on delete cascade,
  email text, full_name text,
  role text not null default 'shop' check (role in ('engineer', 'shop', 'disabled'))
);

-- every new user gets a profile with role 'shop'; make engineers in Table Editor -> profiles -> role
create or replace function public.handle_new_user() returns trigger
language plpgsql security definer set search_path = public as $$
begin
  insert into public.profiles(id, email) values (new.id, new.email) on conflict do nothing;
  return new;
end $$;
drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created after insert on auth.users for each row execute function public.handle_new_user();

-- lock everything: RLS on, no policies for anon/authenticated (only the server's service key can read/write)
alter table public.jobs enable row level security;
alter table public.events enable row level security;
alter table public.rules enable row level security;
alter table public.profiles enable row level security;
drop policy if exists "read own profile" on public.profiles;
create policy "read own profile" on public.profiles for select to authenticated using (auth.uid() = id);

-- storage: private buckets. jobs = engineer files (DXF, sheets, zip). shop = published PDFs only.
insert into storage.buckets (id, name, public) values ('jobs', 'jobs', false) on conflict (id) do nothing;
insert into storage.buckets (id, name, public) values ('shop', 'shop', false) on conflict (id) do nothing;

-- new Supabase projects do not grant table access automatically: the server (service_role) needs it explicitly
grant usage on schema public to service_role, authenticated;
grant select, insert, update, delete on public.jobs, public.events, public.rules, public.profiles to service_role;
grant usage, select on all sequences in schema public to service_role;
grant select on public.profiles to authenticated;
