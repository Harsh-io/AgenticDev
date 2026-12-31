/**
 * Pure Supabase PostgreSQL storage service factory.
 *
 * Supports:
 * - Normalized `project_files` table (id, project_id, user_id, path, content, updated_at)
 *   for per-file persistence.
 * - Automatic backward-compatible fallback to `projects.project_code` if
 *   `project_files` has not been migrated yet.
 * - `run_history` table (id, project_id, user_id, status, output, error_message, created_at).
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

function normalizeFileList(files) {
  if (!Array.isArray(files)) return [];
  return files
    .filter((f) => f && typeof f.path === "string" && f.path.trim())
    .map((f) => ({
      path: f.path.trim(),
      content: typeof f.content === "string" ? f.content : String(f.content ?? ""),
    }));
}

function isMissingProjectFilesTable(error) {
  if (!error) return false;
  const code = String(error.code || "");
  const msg = String(error.message || "").toLowerCase();
  return (
    code === "PGRST205" ||
    code === "42P01" ||
    msg.includes("project_files") && (msg.includes("does not exist") || msg.includes("not found"))
  );
}

function normalizeProject(row, normalizedFiles = null) {
  if (!row) return null;
  return {
    id: row.id,
    userId: row.user_id,
    name: row.project_name || "untitled-project",
    files: normalizedFiles !== null ? normalizedFiles : deserializeProjectFiles(row.project_code),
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

  async function syncProjectFiles(client, { projectId, userId, files }) {
    const cleanFiles = normalizeFileList(files);
    const now = new Date().toISOString();

    const existingRes = await client
      .from("project_files")
      .select("path")
      .eq("project_id", projectId)
      .eq("user_id", userId);

    if (existingRes.error) {
      if (isMissingProjectFilesTable(existingRes.error)) {
        return false; // Fall back to projects.project_code
      }
      throw new Error(`Failed to sync project files: ${existingRes.error.message}`);
    }

    const nextPaths = new Set(cleanFiles.map((f) => f.path));
    const removedPaths = (existingRes.data || [])
      .map((r) => r.path)
      .filter((p) => !nextPaths.has(p));

    for (const stalePath of removedPaths) {
      const { error: delErr } = await client
        .from("project_files")
        .delete()
        .eq("project_id", projectId)
        .eq("user_id", userId)
        .eq("path", stalePath);
      if (delErr) {
        throw new Error(`Failed to remove stale file '${stalePath}': ${delErr.message}`);
      }
    }

    if (cleanFiles.length > 0) {
      const rows = cleanFiles.map((f) => ({
        project_id: projectId,
        user_id: userId,
        path: f.path,
        content: f.content,
        updated_at: now,
      }));

      const { error: upsertErr } = await client
        .from("project_files")
        .upsert(rows, { onConflict: "project_id,path" });

      if (upsertErr) {
        if (isMissingProjectFilesTable(upsertErr)) {
          return false;
        }
        throw new Error(`Failed to save project files: ${upsertErr.message}`);
      }
    }

    return true;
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

    const rows = data || [];
    if (rows.length === 0) return [];

    // Try loading normalized per-file rows in one query; gracefully fall back if table doesn't exist.
    let filesByProject = null;
    let pfQuery = client
      .from("project_files")
      .select("project_id, path, content")
      .order("path", { ascending: true });

    if (userId) {
      pfQuery = pfQuery.eq("user_id", userId);
    }

    const pfRes = await pfQuery;
    if (!pfRes.error && Array.isArray(pfRes.data)) {
      filesByProject = new Map();
      for (const f of pfRes.data) {
        if (!filesByProject.has(f.project_id)) {
          filesByProject.set(f.project_id, []);
        }
        filesByProject.get(f.project_id).push({ path: f.path, content: f.content });
      }
    } else if (pfRes.error && !isMissingProjectFilesTable(pfRes.error)) {
      throw new Error(`Failed to load project files: ${pfRes.error.message}`);
    }

    return rows
      .map((row) => {
        const normalized = filesByProject?.get(row.id);
        return normalizeProject(
          row,
          normalized && normalized.length > 0 ? normalized : null
        );
      })
      .filter(Boolean);
  }

  async function createProject({ userId, name, files = [] }) {
    const client = requireClient();
    if (!userId) {
      throw new Error("Cannot create project without an authenticated user.");
    }

    const cleanName = (name || "my-web-app").trim() || "my-web-app";
    const cleanFiles = normalizeFileList(files);
    const now = new Date().toISOString();

    const { data, error } = await client
      .from("projects")
      .insert({
        user_id: userId,
        project_name: cleanName,
        project_code: serializeProjectFiles(cleanFiles),
        created_at: now,
        updated_at: now,
      })
      .select("id, user_id, project_name, project_code, created_at, updated_at")
      .single();

    if (error) {
      throw new Error(`Failed to create project: ${error.message}`);
    }

    await syncProjectFiles(client, {
      projectId: data.id,
      userId,
      files: cleanFiles,
    });

    return normalizeProject(data, cleanFiles);
  }

  async function updateProject({ id, userId, name, files }) {
    const client = requireClient();
    if (!id) {
      throw new Error("Project id is required to update a project.");
    }

    const cleanFiles = files !== undefined ? normalizeFileList(files) : null;
    let syncedToNormalized = false;

    if (cleanFiles !== null && userId) {
      syncedToNormalized = await syncProjectFiles(client, {
        projectId: id,
        userId,
        files: cleanFiles,
      });
    }

    const patch = {
      updated_at: new Date().toISOString(),
    };

    if (typeof name === "string" && name.trim()) {
      patch.project_name = name.trim();
    }
    if (cleanFiles !== null && !syncedToNormalized) {
      // Keep legacy project_code updated when project_files table is absent
      patch.project_code = serializeProjectFiles(cleanFiles);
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
    return normalizeProject(data, cleanFiles);
  }

  async function deleteProject({ id, userId }) {
    const client = requireClient();
    if (!id) {
      throw new Error("Project id is required to delete a project.");
    }

    // Delete dependent project_files (if table exists) and run_history rows first.
    let pfQuery = client.from("project_files").delete().eq("project_id", id);
    if (userId) {
      pfQuery = pfQuery.eq("user_id", userId);
    }
    const { error: pfError } = await pfQuery;
    if (pfError && !isMissingProjectFilesTable(pfError)) {
      throw new Error(`Failed to delete project files: ${pfError.message}`);
    }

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
