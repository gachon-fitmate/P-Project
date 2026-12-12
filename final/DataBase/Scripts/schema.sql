-- Schema for a NEW clothes table, matching the connected Supabase project (checked 2026-12-11).
-- Column names, types, NOT NULL and defaults were read from the live PostgREST schema.
-- Check, unique and foreign-key constraints cannot be read that way; they are kept as designed.
create table public.clothes (
    id uuid primary key,
    user_id uuid not null references auth.users(id),
    name text not null,
    category text not null check (category in ('top', 'bottom', 'outer')),
    image_bucket text not null,
    image_path text not null,
    image_sha256 text not null,
    image_mime_type text not null,
    image_width integer not null check (image_width > 0),
    image_height integer not null check (image_height > 0),
    color text,
    pattern text,
    is_available boolean not null default false,
    storage_location text,
    created_at timestamptz not null default now(),
    -- Image analysis (DataBase/Scripts/analyze_clothes.py)
    description text,
    attributes jsonb,
    analysis_status text not null default 'pending',
    analyzed_image_sha256 text,
    analysis_error text,
    unique(image_bucket, image_path)
);

alter table public.clothes enable row level security;
grant select on public.clothes to authenticated;
create policy "Users read own clothes" on public.clothes
    for select to authenticated using ((select auth.uid()) = user_id);

-- Private bucket. The importer uses a backend secret/service_role key.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('clothes-images', 'clothes-images', false, 6291456,
        array['image/jpeg', 'image/png', 'image/webp'])
on conflict (id) do nothing;

create policy "Users read own clothing images" on storage.objects
    for select to authenticated
    using (bucket_id = 'clothes-images'
           and (storage.foldername(name))[1] = (select auth.uid())::text);