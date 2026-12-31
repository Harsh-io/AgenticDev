import JSZip from "jszip";

export const MAX_IMPORT_FILES = 150;
export const MAX_IMPORT_FILE_BYTES = 256 * 1024; // 256 KB per file
export const MAX_IMPORT_TOTAL_BYTES = 4 * 1024 * 1024; // 4 MB extracted text total

const IGNORED_DIRS = new Set([
  "node_modules",
  ".git",
  "dist",
  "build",
  "__pycache__",
  ".venv",
  "venv",
  ".next",
  ".nuxt",
  ".pytest_cache",
  ".ruff_cache",
  ".turbo",
  "coverage",
  ".cache",
]);

const BINARY_EXTENSIONS = new Set([
  ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".bmp", ".tiff",
  ".pdf", ".zip", ".gz", ".tar", ".tgz", ".7z", ".rar",
  ".woff", ".woff2", ".ttf", ".eot", ".otf",
  ".mp3", ".mp4", ".wav", ".ogg", ".mov", ".avi", ".webm",
  ".exe", ".dll", ".so", ".dylib", ".bin", ".class", ".pyc", ".pyo",
  ".db", ".sqlite", ".sqlite3", ".lock",
]);

function shouldSkipPath(relPath) {
  if (!relPath || relPath.endsWith("/")) return true;
  const parts = relPath.split("/").filter(Boolean);
  if (parts.length === 0 || parts.includes("..")) return true;
  if (parts.some((p) => IGNORED_DIRS.has(p))) return true;

  const fileName = parts[parts.length - 1];
  if (fileName === ".DS_Store") return true;
  if (fileName.startsWith(".env") && fileName !== ".env.example") return true;

  const dot = fileName.lastIndexOf(".");
  if (dot !== -1) {
    const ext = fileName.slice(dot).toLowerCase();
    if (BINARY_EXTENSIONS.has(ext)) return true;
  }
  return false;
}

function stripCommonRoot(entries) {
  const withSlash = entries.filter((e) => e.path.includes("/"));
  if (withSlash.length !== entries.length || entries.length === 0) {
    return { rootName: null, entries };
  }
  const firstRoot = entries[0].path.split("/")[0];
  const allShareRoot = entries.every((e) => e.path.startsWith(`${firstRoot}/`));
  if (!allShareRoot) {
    return { rootName: null, entries };
  }
  return {
    rootName: firstRoot,
    entries: entries.map((e) => ({
      ...e,
      path: e.path.slice(firstRoot.length + 1),
    })),
  };
}

function containsNullByte(text) {
  return text.indexOf("\u0000") !== -1;
}

/**
 * Import a local folder selected via `<input type="file" webkitdirectory />`.
 * Returns `{ name, files, skippedCount }`.
 */
export async function importLocalFolder(fileList) {
  const rawEntries = Array.from(fileList || []).map((file) => ({
    path: (file.webkitRelativePath || file.name).replace(/\\/g, "/").replace(/^\/+/, ""),
    file,
  }));

  if (rawEntries.length === 0) {
    throw new Error("No files were selected.");
  }

  const { rootName, entries } = stripCommonRoot(rawEntries);
  const files = [];
  let skippedCount = 0;
  let totalBytes = 0;

  for (const entry of entries) {
    if (shouldSkipPath(entry.path)) {
      skippedCount += 1;
      continue;
    }
    if (entry.file.size > MAX_IMPORT_FILE_BYTES) {
      skippedCount += 1;
      continue;
    }
    if (files.length >= MAX_IMPORT_FILES) {
      skippedCount += 1;
      continue;
    }
    if (totalBytes + entry.file.size > MAX_IMPORT_TOTAL_BYTES) {
      skippedCount += 1;
      continue;
    }

    const content = await entry.file.text();
    if (containsNullByte(content)) {
      skippedCount += 1;
      continue;
    }

    totalBytes += entry.file.size;
    files.push({ path: entry.path, content });
  }

  if (files.length === 0) {
    throw new Error(
      "No supported text source files were found in the selected folder."
    );
  }

  return {
    name: rootName || "imported-folder",
    files,
    skippedCount,
  };
}

/**
 * Import a ZIP archive using JSZip.
 * Returns `{ name, files, skippedCount }`.
 */
export async function importZipArchive(zipFile) {
  if (!zipFile) {
    throw new Error("Please choose a .zip file to import.");
  }

  const zip = await JSZip.loadAsync(zipFile);
  const rawEntries = [];

  zip.forEach((relativePath, zipEntry) => {
    if (zipEntry.dir) return;
    const normalized = relativePath.replace(/\\/g, "/").replace(/^\/+/, "");
    rawEntries.push({ path: normalized, zipEntry });
  });

  if (rawEntries.length === 0) {
    throw new Error("The selected ZIP archive is empty.");
  }

  const { rootName, entries } = stripCommonRoot(rawEntries);
  const fallbackName = zipFile.name.replace(/\.zip$/i, "").trim() || "imported-project";
  const files = [];
  let skippedCount = 0;
  let totalBytes = 0;

  for (const entry of entries) {
    if (shouldSkipPath(entry.path)) {
      skippedCount += 1;
      continue;
    }
    if (files.length >= MAX_IMPORT_FILES) {
      skippedCount += 1;
      continue;
    }

    const content = await entry.zipEntry.async("string");
    const approxBytes = content.length;
    if (
      approxBytes > MAX_IMPORT_FILE_BYTES ||
      totalBytes + approxBytes > MAX_IMPORT_TOTAL_BYTES ||
      containsNullByte(content)
    ) {
      skippedCount += 1;
      continue;
    }

    totalBytes += approxBytes;
    files.push({ path: entry.path, content });
  }

  if (files.length === 0) {
    throw new Error(
      "No supported text source files were found inside the ZIP archive."
    );
  }

  return {
    name: rootName || fallbackName,
    files,
    skippedCount,
  };
}
