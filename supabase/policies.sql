-- Browser-only version: the website talks to Supabase directly with the PUBLIC key.
-- Security comes from these rules: engineers do everything, boilermakers (shop) only read published jobs and their PDFs.
-- Run once after schema.sql (safe to run again).

create or replace function public.my_role() returns text
language sql stable security definer set search_path = public as $$
  select coalesce((select role from public.profiles where id = auth.uid()), 'none')
$$;
grant execute on function public.my_role() to authenticated;

grant select, insert, update, delete on public.jobs, public.events, public.rules to authenticated;
grant select, update on public.profiles to authenticated;
grant usage, select on all sequences in schema public to authenticated;

-- jobs
drop policy if exists "engineer all jobs" on public.jobs;
create policy "engineer all jobs" on public.jobs for all to authenticated
  using (public.my_role() = 'engineer') with check (public.my_role() = 'engineer');
drop policy if exists "shop reads published" on public.jobs;
create policy "shop reads published" on public.jobs for select to authenticated
  using (published and public.my_role() in ('shop', 'engineer'));

-- events, rules: engineers only
drop policy if exists "engineer events" on public.events;
create policy "engineer events" on public.events for all to authenticated
  using (public.my_role() = 'engineer') with check (public.my_role() = 'engineer');
drop policy if exists "engineer rules" on public.rules;
create policy "engineer rules" on public.rules for all to authenticated
  using (public.my_role() = 'engineer') with check (public.my_role() = 'engineer');

-- profiles: everyone reads own row; engineers read all and change roles
drop policy if exists "engineer reads profiles" on public.profiles;
create policy "engineer reads profiles" on public.profiles for select to authenticated using (public.my_role() = 'engineer');
drop policy if exists "engineer updates profiles" on public.profiles;
create policy "engineer updates profiles" on public.profiles for update to authenticated
  using (public.my_role() = 'engineer') with check (public.my_role() = 'engineer');

-- storage: bucket jobs = engineers only; bucket shop = engineers write, shop + engineers read
drop policy if exists "engineer jobs bucket" on storage.objects;
create policy "engineer jobs bucket" on storage.objects for all to authenticated
  using (bucket_id = 'jobs' and public.my_role() = 'engineer') with check (bucket_id = 'jobs' and public.my_role() = 'engineer');
drop policy if exists "engineer shop bucket" on storage.objects;
create policy "engineer shop bucket" on storage.objects for all to authenticated
  using (bucket_id = 'shop' and public.my_role() = 'engineer') with check (bucket_id = 'shop' and public.my_role() = 'engineer');
drop policy if exists "shop reads pdfs" on storage.objects;
create policy "shop reads pdfs" on storage.objects for select to authenticated
  using (bucket_id = 'shop' and public.my_role() in ('shop', 'engineer'));
