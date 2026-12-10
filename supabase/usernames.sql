-- Username logins: accounts are <username>@he-drawings.local (no mailbox). Engineers reset passwords from the site.
create or replace function public.set_user_password(uid uuid, new_password text) returns void
language plpgsql security definer set search_path = public, extensions, auth as $$
begin
  if public.my_role() <> 'engineer' then raise exception 'only engineers can reset passwords'; end if;
  if length(coalesce(new_password, '')) < 8 then raise exception 'password must be at least 8 characters'; end if;
  update auth.users set encrypted_password = extensions.crypt(new_password, extensions.gen_salt('bf')), updated_at = now() where id = uid;
  if not found then raise exception 'user not found'; end if;
end $$;
revoke all on function public.set_user_password(uuid, text) from public, anon;
grant execute on function public.set_user_password(uuid, text) to authenticated;
