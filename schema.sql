-- Run this in Supabase: SQL Editor -> New query

create table if not exists audio_files (
  id           uuid primary key default gen_random_uuid(),
  storage_path text not null,
  filename     text,
  content_type text,
  size_bytes   bigint,
  created_at   timestamptz not null default now()
);

create table if not exists signals (
  id          uuid primary key default gen_random_uuid(),
  payload     jsonb not null,
  created_at  timestamptz not null default now()
);

-- Lock the tables down; the API uses the service role key, which bypasses RLS.
alter table audio_files enable row level security;
alter table signals     enable row level security;

-- Storage bucket (private). You can also create it in the dashboard: Storage -> New bucket -> "audio" (private).
insert into storage.buckets (id, name, public)
values ('audio', 'audio', false)
on conflict (id) do nothing;
