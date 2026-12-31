-- ============================================================
-- Migration: Normalized per-file storage (`project_files`)
-- Run once in Supabase Dashboard -> SQL Editor.
-- ============================================================

create table if not exists public.project_files (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references public.projects(id) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade,
  path text not null,
  content text not null default '',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (project_id, path)
);

create index if not exists idx_project_files_project_id
  on public.project_files (project_id);

create index if not exists idx_project_files_user_id
  on public.project_files (user_id);

alter table public.project_files enable row level security;

drop policy if exists "Users can view own project files" on public.project_files;
create policy "Users can view own project files"
  on public.project_files for select
  using (auth.uid() = user_id);

drop policy if exists "Users can insert own project files" on public.project_files;
create policy "Users can insert own project files"
  on public.project_files for insert
  with check (auth.uid() = user_id);

drop policy if exists "Users can update own project files" on public.project_files;
create policy "Users can update own project files"
  on public.project_files for update
  using (auth.uid() = user_id)
  with check (auth.uid() = user_id);

drop policy if exists "Users can delete own project files" on public.project_files;
create policy "Users can delete own project files"
  on public.project_files for delete
  using (auth.uid() = user_id);
