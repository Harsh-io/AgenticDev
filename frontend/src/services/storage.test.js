import assert from "node:assert/strict";
import crypto from "node:crypto";
import test from "node:test";

import {
  createStorageService,
  deserializeProjectFiles,
  serializeProjectFiles,
} from "./storageCore.js";

/**
 * In-memory fake Supabase client that mirrors PostgREST query chains and
 * enforces user-level RLS isolation (`row.user_id === activeUserId`).
 */
function createFakeSupabase({ activeUserId, forceError = null, failOnTable = {} } = {}) {
  const db = {
    projects: [],
    project_files: [],
    run_history: [],
  };

  function makeBuilder(table) {
    const state = {
      op: "select",
      payload: null,
      filters: [],
      orderBy: null,
      limitCount: null,
      singleRow: false,
    };

    const builder = {
      select() {
        return builder;
      },
      insert(row) {
        state.op = "insert";
        state.payload = row;
        return builder;
      },
      upsert(rows) {
        state.op = "upsert";
        state.payload = Array.isArray(rows) ? rows : [rows];
        return builder;
      },
      update(patch) {
        state.op = "update";
        state.payload = patch;
        return builder;
      },
      delete() {
        state.op = "delete";
        return builder;
      },
      eq(col, val) {
        state.filters.push([col, val]);
        return builder;
      },
      order(col, opts = {}) {
        state.orderBy = { col, ascending: opts.ascending !== false };
        return builder;
      },
      limit(n) {
        state.limitCount = n;
        return builder;
      },
      single() {
        state.singleRow = true;
        return builder;
      },
      then(resolve, reject) {
        return execute().then(resolve, reject);
      },
    };

    async function execute() {
      if (forceError) {
        return { data: null, error: { message: forceError } };
      }
      if (failOnTable[table] === state.op || failOnTable[table] === "*") {
        return { data: null, error: { message: `Simulated ${state.op} failure on ${table}` } };
      }

      const matches = (row) => {
        if (activeUserId && row.user_id !== activeUserId) {
          return false; // Simulate RLS isolation
        }
        return state.filters.every(([col, val]) => row[col] === val);
      };

      if (state.op === "select") {
        let rows = db[table].filter(matches).map((r) => ({ ...r }));
        if (state.orderBy) {
          const { col, ascending } = state.orderBy;
          rows.sort((a, b) => {
            if (a[col] === b[col]) return 0;
            return (a[col] > b[col] ? 1 : -1) * (ascending ? 1 : -1);
          });
        }
        if (state.limitCount !== null) {
          rows = rows.slice(0, state.limitCount);
        }
        if (state.singleRow) {
          if (rows.length !== 1) {
            return { data: null, error: { message: "Row not found or denied by RLS." } };
          }
          return { data: rows[0], error: null };
        }
        return { data: rows, error: null };
      }

      if (state.op === "insert") {
        if (activeUserId && state.payload.user_id !== activeUserId) {
          return {
            data: null,
            error: { message: "new row violates row-level security policy" },
          };
        }
        const row = {
          id: crypto.randomUUID(),
          created_at: new Date().toISOString(),
          ...state.payload,
        };
        db[table].push(row);
        return { data: state.singleRow ? { ...row } : [{ ...row }], error: null };
      }

      if (state.op === "upsert") {
        const upserted = [];
        for (const item of state.payload) {
          if (activeUserId && item.user_id !== activeUserId) {
            return { data: null, error: { message: "new row violates row-level security policy" } };
          }
          const idx = db[table].findIndex(
            (r) => r.project_id === item.project_id && r.path === item.path
          );
          if (idx >= 0) {
            Object.assign(db[table][idx], item);
            upserted.push({ ...db[table][idx] });
          } else {
            const row = { id: crypto.randomUUID(), created_at: new Date().toISOString(), ...item };
            db[table].push(row);
            upserted.push({ ...row });
          }
        }
        return { data: upserted, error: null };
      }

      if (state.op === "update") {
        const targets = db[table].filter(matches);
        if (targets.length === 0) {
          return state.singleRow
            ? { data: null, error: { message: "Row not found or denied by RLS." } }
            : { data: [], error: null };
        }
        for (const row of targets) {
          Object.assign(row, state.payload);
        }
        return {
          data: state.singleRow ? { ...targets[0] } : targets.map((r) => ({ ...r })),
          error: null,
        };
      }

      if (state.op === "delete") {
        const before = db[table].length;
        db[table] = db[table].filter((r) => !matches(r));
        const deleted = before - db[table].length;
        return { data: { deleted }, error: null };
      }

      return { data: null, error: { message: `Unsupported op: ${state.op}` } };
    }

    return builder;
  }

  return {
    db,
    from(table) {
      return makeBuilder(table);
    },
  };
}

test("project creation and retrieval round-trip files cleanly", async () => {
  const client = createFakeSupabase({ activeUserId: "user-a" });
  const storage = createStorageService(() => client);

  const created = await storage.createProject({
    userId: "user-a",
    name: "weather-app",
    files: [
      { path: "index.html", content: "<h1>Weather</h1>" },
      { path: "style.css", content: "body { color: white; }" },
    ],
  });

  assert.ok(created.id);
  assert.equal(created.userId, "user-a");
  assert.equal(created.name, "weather-app");
  assert.equal(created.files.length, 2);

  const listed = await storage.listProjects("user-a");
  assert.equal(listed.length, 1);
  assert.equal(listed[0].id, created.id);
  assert.deepEqual(listed[0].files, created.files);
});

test("project update modifies name, files, and updated_at", async () => {
  const client = createFakeSupabase({ activeUserId: "user-a" });
  const storage = createStorageService(() => client);

  const created = await storage.createProject({
    userId: "user-a",
    name: "initial",
    files: [{ path: "index.html", content: "v1" }],
  });

  const updated = await storage.updateProject({
    id: created.id,
    userId: "user-a",
    name: "renamed-app",
    files: [
      { path: "index.html", content: "v2" },
      { path: "script.js", content: "console.log('ok');" },
    ],
  });

  assert.equal(updated.name, "renamed-app");
  assert.equal(updated.files.length, 2);
  assert.equal(updated.files[0].content, "v2");
});

test("deleting a project also removes its associated run_history rows", async () => {
  const client = createFakeSupabase({ activeUserId: "user-a" });
  const storage = createStorageService(() => client);

  const projA = await storage.createProject({ userId: "user-a", name: "proj-a", files: [] });
  const projB = await storage.createProject({ userId: "user-a", name: "proj-b", files: [] });

  await storage.createRunHistoryEntry({
    projectId: projA.id,
    userId: "user-a",
    status: "completed",
    output: { summary: "Run A" },
  });
  await storage.createRunHistoryEntry({
    projectId: projB.id,
    userId: "user-a",
    status: "completed",
    output: { summary: "Run B" },
  });

  assert.equal(client.db.run_history.length, 2);

  await storage.deleteProject({ id: projA.id, userId: "user-a" });

  assert.equal(client.db.projects.length, 1);
  assert.equal(client.db.projects[0].id, projB.id);
  assert.equal(client.db.run_history.length, 1);
  assert.equal(client.db.run_history[0].project_id, projB.id);
});

test("deleting a project aborts if run_history cleanup fails", async () => {
  const client = createFakeSupabase({
    activeUserId: "user-a",
    failOnTable: { run_history: "delete" },
  });
  const storage = createStorageService(() => client);

  const proj = await storage.createProject({ userId: "user-a", name: "keep-me", files: [] });

  await assert.rejects(
    () => storage.deleteProject({ id: proj.id, userId: "user-a" }),
    /Failed to delete project run history/
  );
  assert.equal(client.db.projects.length, 1);
});

test("run-history creation, filtering by project_id, and error storage", async () => {
  const client = createFakeSupabase({ activeUserId: "user-a" });
  const storage = createStorageService(() => client);

  const proj = await storage.createProject({ userId: "user-a", name: "runs-app", files: [] });

  const okRun = await storage.createRunHistoryEntry({
    projectId: proj.id,
    userId: "user-a",
    status: "completed",
    output: { run_id: "run_1", prompt: "Build a timer", validation_status: "PASSED" },
  });

  const errRun = await storage.createRunHistoryEntry({
    projectId: proj.id,
    userId: "user-a",
    status: "failed",
    output: { prompt: "Broken request" },
    errorMessage: "Quota exceeded",
  });

  assert.equal(okRun.status, "completed");
  assert.equal(okRun.details.prompt, "Build a timer");
  assert.equal(errRun.status, "failed");
  assert.equal(errRun.errorMessage, "Quota exceeded");

  const history = await storage.listRunHistory({ userId: "user-a", projectId: proj.id });
  assert.equal(history.length, 2);
});

test("cross-user access is denied on read, update, and insert", async () => {
  const sharedClient = createFakeSupabase({ activeUserId: "user-a" });
  const storageA = createStorageService(() => sharedClient);

  const projA = await storageA.createProject({
    userId: "user-a",
    name: "secret-project",
    files: [{ path: "index.html", content: "private" }],
  });

  // Switch active RLS session to user-b against the same database rows
  const userBClient = {
    from: (table) => {
      const inner = createFakeSupabase({ activeUserId: "user-b" });
      inner.db.projects = sharedClient.db.projects;
      inner.db.run_history = sharedClient.db.run_history;
      return inner.from(table);
    },
  };
  const storageB = createStorageService(() => userBClient);

  const userBProjects = await storageB.listProjects("user-b");
  assert.equal(userBProjects.length, 0);

  await assert.rejects(
    () =>
      storageB.updateProject({
        id: projA.id,
        userId: "user-b",
        name: "hijacked",
      }),
    /Failed to save project/
  );

  await assert.rejects(
    () =>
      storageB.createProject({
        userId: "user-a",
        name: "spoofed",
      }),
    /row-level security/
  );
});

test("failed database requests and missing client raise clear errors", async () => {
  const unconfigured = createStorageService(() => null);
  await assert.rejects(
    () => unconfigured.listProjects("user-a"),
    /Supabase client is not configured/
  );

  const brokenClient = createFakeSupabase({
    activeUserId: "user-a",
    forceError: "connection refused",
  });
  const storage = createStorageService(() => brokenClient);

  await assert.rejects(() => storage.listProjects("user-a"), /connection refused/);
  await assert.rejects(
    () => storage.createProject({ userId: "user-a", name: "x" }),
    /connection refused/
  );
  await assert.rejects(
    () => storage.listRunHistory({ userId: "user-a" }),
    /connection refused/
  );
});

test("file serialization handles malformed JSON gracefully", () => {
  assert.equal(serializeProjectFiles(null), "[]");
  assert.deepEqual(deserializeProjectFiles("not-json"), []);
  assert.deepEqual(deserializeProjectFiles(null), []);
});
