-- Apply once after schema.sql, if these recommendation tables do not exist yet.
create table public.clothing_preferences (
    user_id uuid not null references auth.users(id),
    clothing_id uuid not null references public.clothes(id) on delete cascade,
    score double precision not null default 0,
    primary key (user_id, clothing_id)
);
alter table public.clothing_preferences enable row level security;
grant select on public.clothing_preferences to authenticated;
create policy "Users read own clothing preferences" on public.clothing_preferences
    for select to authenticated using ((select auth.uid()) = user_id);

create table public.recommendation_history (
    id uuid primary key,
    user_id uuid not null references auth.users(id),
    query text not null,
    outfits jsonb not null,
    created_at timestamptz not null default now()
);
alter table public.recommendation_history enable row level security;
grant select, insert on public.recommendation_history to authenticated;
create policy "Users read own recommendations" on public.recommendation_history
    for select to authenticated using ((select auth.uid()) = user_id);
create policy "Users save own recommendations" on public.recommendation_history
    for insert to authenticated with check ((select auth.uid()) = user_id);
