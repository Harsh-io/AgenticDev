/**
 * Pure Supabase PostgreSQL storage service factory.
 *
 * Strictly matches the existing database schema:
 *
 * projects:
 *   - id            uuid (PK, default gen_random_uuid())
 *   - user_id       uuid (NOT NULL)
 *   - project_name  text (NOT NULL)
 *   - project_code  text (nullable)  -> JSON-serialized array of { path, content }
 *   - created_at    timestamptz (default now())
 *   - updated_at    timestamptz (default now())
 *
 * run_history:
 *   - id            uuid (PK, default gen_random_uuid())
 *   - project_id    uuid (NOT NULL)
 *   - user_id       uuid (NOT NULL)
 *   - status        text (NOT NULL)
 *   - output        text (nullable)
 *   - error_message text (nullable)
 *   - created_at    timestamptz (default now())
 */

export function serializeProjectFiles(files) {
  if (!Array.isArray(files)) return "[]";
  return JSON.stringify(
    files
      .filter((f) => f && typeof f.path === "string")
      .map((f) => ({
        path: f.path,
        content: typeof f.content === "string" ? f.content : String(f.content ?? ""),
      }))
  );
}

export function deserializeProjectFiles(projectCode) {
  if (!projectCode) return [];
  if (Array.isArray(projectCode)) return projectCode;

  try {
    const parsed = JSON.parse(projectCode);
    if (Array.isArray(parsed)) {
      return parsed.filter(
        (f) => f && typeof f.path === "string" && typeof f.content === "string"
      );
    }
  } catch {
    // Gracefully handle legacy plain-text project_code values if any exist.
  }
  return [];
}

function normalizeProject(row) {
  if (!row) return null;
  return {
    id: row.id,
    userId: row.user_id,
    name: row.project_name || "untitled-project",
    files: deserializeProjectFiles(row.project_code),
    createdAt: row.created_at,
    updatedAt: row.updated_at,
  };
}

function normalizeRun(row) {
  if (!row) return null;
  let parsedOutput = null;
  if (typeof row.output === "string" && row.output.trim()) {
    try {
      parsedOutput = JSON.parse(row.output);
    } catch {
      parsedOutput = { summary: row.output };
    }
  }
  return {
    id: row.id,
    projectId: row.project_id,
    userId: row.user_id,
    status: row.status,
    output: row.output,
    details: parsedOutput,
    errorMessage: row.error_message,
    createdAt: row.created_at,
  };
}

export function createStorageService(getClient) {
  function requireClient() {
    const client = typeof getClient === "function" ? getClient() : getClient;
    if (!client) {
      throw new Error(
        "Supabase client is not configured. Check VITE_SUPABASE_URL and VITE_SUPABASE_PUBLISHABLE_KEY."
      );
    }
    return client;
  }

  async function listProjects(userId) {
    const client = requireClient();
    let query = client
      .from("projects")
      .select("id, user_id, project_name, project_code, created_at, updated_at")
      .order("updated_at", { ascending: false });

    if (userId) {
      query = query.eq("user_id", userId);
    }

    const { data, error } = await query;
    if (error) {
      throw new Error(`Failed to load projects: ${error.message}`);
    }
    return (data || []).map(normalizeProject).filter(Boolean);
  }

  async function createProject({ userId, name, files = [] }) {
    const client = requireClient();
    if (!userId) {
      throw new Error("Cannot create project without an authenticated user.");
    }

    const cleanName = (name || "my-web-app").trim() || "my-web-app";
    const now = new Date().toISOString();

    const { data, error } = await client
      .from("projects")
      .insert({
        user_id: userId,
        project_name: cleanName,
        project_code: serializeProjectFiles(files),
        created_at: now,
        updated_at: now,
      })
      .select("id, user_id, project_name, project_code, created_at, updated_at")
      .single();

    if (error) {
      throw new Error(`Failed to create project: ${error.message}`);
    }
    return normalizeProject(data);
  }

  async function updateProject({ id, userId, name, files }) {
    const client = requireClient();
    if (!id) {
      throw new Error("Project id is required to update a project.");
    }

    const patch = {
      updated_at: new Date().toISOString(),
    };

    if (typeof name === "string" && name.trim()) {
      patch.project_name = name.trim();
    }
    if (files !== undefined) {
      patch.project_code = serializeProjectFiles(files);
    }

    let query = client.from("projects").update(patch).eq("id", id);
    if (userId) {
      query = query.eq("user_id", userId);
    }

    const { data, error } = await query
      .select("id, user_id, project_name, project_code, created_at, updated_at")
      .single();

    if (error) {
      throw new Error(`Failed to save project: ${error.message}`);
    }
    return normalizeProject(data);
  }

  async function deleteProject({ id, userId }) {
    const client = requireClient();
    if (!id) {
      throw new Error("Project id is required to delete a project.");
    }

    // Delete dependent run_history rows first so deletion succeeds even without ON DELETE CASCADE.
    let runsQuery = client.from("run_history").delete().eq("project_id", id);
    if (userId) {
      runsQuery = runsQuery.eq("user_id", userId);
    }
    const { error: runsError } = await runsQuery;
    if (runsError) {
      throw new Error(`Failed to delete project run history: ${runsError.message}`);
    }

    let query = client.from("projects").delete().eq("id", id);
    if (userId) {
      query = query.eq("user_id", userId);
    }

    const { error } = await query;
    if (error) {
      throw new Error(`Failed to delete project: ${error.message}`);
    }
    return true;
  }

  async function listRunHistory({ userId, projectId = null, limit = 50 } = {}) {
    const client = requireClient();
    let query = client
      .from("run_history")
      .select("id, project_id, user_id, status, output, error_message, created_at")
      .order("created_at", { ascending: false })
      .limit(limit);

    if (userId) {
      query = query.eq("user_id", userId);
    }
    if (projectId) {
      query = query.eq("project_id", projectId);
    }

    const { data, error } = await query;
    if (error) {
      throw new Error(`Failed to load run history: ${error.message}`);
    }
    return (data || []).map(normalizeRun).filter(Boolean);
  }

  async function createRunHistoryEntry({
    projectId,
    userId,
    status,
    output = null,
    errorMessage = null,
  }) {
    const client = requireClient();
    if (!userId) {
      throw new Error("Cannot save run history without an authenticated user.");
    }
    if (!projectId) {
      throw new Error("Cannot save run history without a project_id.");
    }

    const serializedOutput =
      output === null || output === undefined
        ? null
        : typeof output === "string"
          ? output
          : JSON.stringify(output);

    const { data, error } = await client
      .from("run_history")
      .insert({
        project_id: projectId,
        user_id: userId,
        status: String(status || "completed"),
        output: serializedOutput,
        error_message: errorMessage ? String(errorMessage) : null,
      })
      .select("id, project_id, user_id, status, output, error_message, created_at")
      .single();

    if (error) {
      throw new Error(`Failed to record run history: ${error.message}`);
    }
    return normalizeRun(data);
  }

  return {
    listProjects,
    createProject,
    updateProject,
    deleteProject,
    listRunHistory,
    createRunHistoryEntry,
  };
}
