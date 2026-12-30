import { supabase } from "../lib/supabase";
import {
  createStorageService,
  deserializeProjectFiles,
  serializeProjectFiles,
} from "./storageCore";

export { deserializeProjectFiles, serializeProjectFiles };

const service = createStorageService(() => supabase);

export const {
  listProjects,
  createProject,
  updateProject,
  deleteProject,
  listRunHistory,
  createRunHistoryEntry,
} = service;
