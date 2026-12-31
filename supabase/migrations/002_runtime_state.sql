-- ============================================================
-- Migration: Durable Runtime State & SSE Event Replay
-- Run once in Supabase Dashboard -> SQL Editor.
-- Backend accesses these tables via SUPABASE_SERVICE_ROLE_KEY only.
-- Never expose SUPABASE_SERVICE_ROLE_KEY in frontend code.
-- ============================================================

create table if not exists public.workflow_runs (
  run_id text primary key,
  user_id uuid not null references auth.users(id) on delete cascade,
  prompt text not null default '',
  status text not null default 'active',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists idx_workflow_runs_user_id
  on public.workflow_runs (user_id);

create index if not exists idx_workflow_runs_updated_at
  on public.workflow_runs (updated_at);

alter table public.workflow_runs enable row level security;

create table if not exists public.workflow_approvals (
  run_id text not null,
  approval_type text not null,
  user_id uuid,
  message text not null default '',
  status text not null default 'pending',
  approved_by text,
  reason text,
  edited_plan text,
  rethink boolean not null default false,
  created_at timestamptz not null default now(),
  resolved_at timestamptz,
  primary key (run_id, approval_type)
);

create index if not exists idx_workflow_approvals_status_created
  on public.workflow_approvals (status, created_at);

alter table public.workflow_approvals enable row level security;

create table if not exists public.workflow_events (
  id bigserial primary key,
  run_id text not null,
  user_id uuid,
  event_type text not null,
  payload jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);

create index if not exists idx_workflow_events_run_id_id
  on public.workflow_events (run_id, id);

alter table public.workflow_events enable row level security;

create table if not exists public.github_connections (
  user_id uuid primary key references auth.users(id) on delete cascade,
  access_token text not null,
  login text not null default 'github-user',
  avatar_url text not null default '',
  updated_at timestamptz not null default now()
);

alter table public.github_connections enable row level security;
