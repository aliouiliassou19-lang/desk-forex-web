-- Desk Forex V2 : base du journal (Supabase, offre gratuite).
-- A coller UNE fois dans Supabase : SQL Editor -> New query -> coller -> Run.
-- Securite :
--   * Row Level Security : chaque compte ne voit et ne modifie QUE ses propres trades. Rien n'est public.
--   * Depuis le site, seuls 4 champs sont modifiables (setup, plan respecte, etiquette, capture) ;
--     les chiffres venus de MT5 ne peuvent pas etre changes a la main.
--   * Le script du PC n'a pas la cle principale : il utilise une « cle d'envoi » qui peut seulement
--     AJOUTER ou mettre a jour des trades (fonction ingest_trades). Seule son empreinte SHA-256 est en base.
-- Aucun ordre de bourse n'est passe par ce systeme : c'est un journal.

create extension if not exists pgcrypto with schema extensions;

-- ------------------------------------------------------------------ trades
create table if not exists public.trades (
  id            bigint generated always as identity primary key,
  user_id       uuid not null references auth.users (id) on delete cascade,
  account       text not null,                          -- compte MT5 (numero), pour distinguer plusieurs comptes
  ticket        bigint not null,                        -- identifiant de la position MT5
  symbol        text not null,
  side          text not null check (side in ('buy', 'sell')),
  volume        numeric not null,
  open_time     timestamptz not null,
  close_time    timestamptz not null,
  open_price    numeric not null,
  close_price   numeric not null,
  sl            numeric,                                -- premier stop connu (pour le calcul en R)
  tp            numeric,
  profit        numeric not null,                       -- resultat brut en devise du compte
  commission    numeric not null default 0,             -- cout (positif)
  swap          numeric not null default 0,
  r_multiple    numeric,                                -- resultat en R (vide si pas de stop)
  duration_min  integer,
  session       text,
  -- les 3 champs remplis sur le telephone (+ capture facultative)
  setup         text check (setup is null or char_length(setup) <= 40),
  plan_ok       boolean,
  tag           text check (tag is null or char_length(tag) <= 40),
  screenshot_path text check (screenshot_path is null or char_length(screenshot_path) <= 200),
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now(),
  unique (user_id, account, ticket)
);
create index if not exists trades_user_close on public.trades (user_id, close_time desc);

alter table public.trades enable row level security;
drop policy if exists "mes trades : lecture" on public.trades;
drop policy if exists "mes trades : modification" on public.trades;
drop policy if exists "mes trades : suppression" on public.trades;
create policy "mes trades : lecture" on public.trades for select to authenticated using (auth.uid() = user_id);
create policy "mes trades : modification" on public.trades for update to authenticated using (auth.uid() = user_id) with check (auth.uid() = user_id);
create policy "mes trades : suppression" on public.trades for delete to authenticated using (auth.uid() = user_id);

revoke all on public.trades from anon, authenticated;
grant select, delete on public.trades to authenticated;
grant update (setup, plan_ok, tag, screenshot_path, updated_at) on public.trades to authenticated;

-- ------------------------------------------------------------------ cles d'envoi (empreintes seulement)
create table if not exists public.ingest_keys (
  key_hash   text primary key,                          -- SHA-256 de la cle (la cle elle-meme reste sur le PC)
  email      text not null,                             -- compte Supabase auquel les trades sont ranges
  label      text,
  created_at timestamptz not null default now(),
  last_used  timestamptz
);
alter table public.ingest_keys enable row level security;   -- aucune regle : invisible depuis le site et l'API
revoke all on public.ingest_keys from anon, authenticated;

-- ------------------------------------------------------------------ envoi des trades depuis le PC
create or replace function public.ingest_trades(p_key text, p_trades jsonb)
returns integer
language plpgsql
security definer
set search_path = public, extensions
as $$
declare
  v_hash text := encode(extensions.digest(coalesce(p_key, ''), 'sha256'), 'hex');
  v_email text;
  v_user uuid;
  n integer := 0;
  t jsonb;
begin
  select email into v_email from public.ingest_keys where key_hash = v_hash;
  if v_email is null then
    raise exception 'cle d''envoi inconnue' using errcode = '28000';
  end if;
  select id into v_user from auth.users where lower(email) = lower(v_email) limit 1;
  if v_user is null then
    raise exception 'compte % introuvable : cree-le dans Authentication -> Users', v_email using errcode = '28000';
  end if;
  if jsonb_typeof(p_trades) <> 'array' or jsonb_array_length(p_trades) > 500 then
    raise exception 'format refuse (500 trades au maximum par envoi)';
  end if;
  for t in select * from jsonb_array_elements(p_trades) loop
    insert into public.trades (user_id, account, ticket, symbol, side, volume, open_time, close_time, open_price, close_price,
                               sl, tp, profit, commission, swap, r_multiple, duration_min, session)
    values (v_user, left(t->>'account', 40), (t->>'ticket')::bigint, left(t->>'symbol', 20), t->>'side', (t->>'volume')::numeric,
            (t->>'open_time')::timestamptz, (t->>'close_time')::timestamptz, (t->>'open_price')::numeric, (t->>'close_price')::numeric,
            nullif(t->>'sl', '')::numeric, nullif(t->>'tp', '')::numeric, (t->>'profit')::numeric,
            coalesce((t->>'commission')::numeric, 0), coalesce((t->>'swap')::numeric, 0),
            nullif(t->>'r_multiple', '')::numeric, (t->>'duration_min')::integer, left(t->>'session', 20))
    on conflict (user_id, account, ticket) do update set
      close_time = excluded.close_time, close_price = excluded.close_price, profit = excluded.profit,
      commission = excluded.commission, swap = excluded.swap, sl = coalesce(trades.sl, excluded.sl),
      tp = coalesce(trades.tp, excluded.tp), r_multiple = coalesce(trades.r_multiple, excluded.r_multiple),
      duration_min = excluded.duration_min, session = excluded.session, updated_at = now();
    n := n + 1;
  end loop;
  update public.ingest_keys set last_used = now() where key_hash = v_hash;
  return n;
end
$$;
revoke all on function public.ingest_trades(text, jsonb) from public;
grant execute on function public.ingest_trades(text, jsonb) to anon, authenticated;

-- ------------------------------------------------------------------ captures d'ecran (stockage prive)
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('captures', 'captures', false, 2097152, array['image/jpeg', 'image/png', 'image/webp'])
on conflict (id) do nothing;
drop policy if exists "mes captures : lecture" on storage.objects;
drop policy if exists "mes captures : ajout" on storage.objects;
drop policy if exists "mes captures : suppression" on storage.objects;
create policy "mes captures : lecture" on storage.objects for select to authenticated
  using (bucket_id = 'captures' and (storage.foldername(name))[1] = auth.uid()::text);
create policy "mes captures : ajout" on storage.objects for insert to authenticated
  with check (bucket_id = 'captures' and (storage.foldername(name))[1] = auth.uid()::text);
create policy "mes captures : suppression" on storage.objects for delete to authenticated
  using (bucket_id = 'captures' and (storage.foldername(name))[1] = auth.uid()::text);
