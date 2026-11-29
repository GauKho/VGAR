import { execFile } from "node:child_process";
import { readFile } from "node:fs/promises";
import { dirname, isAbsolute, join } from "node:path";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";

const execute = promisify(execFile);
const backend = fileURLToPath(new URL("../telemetry.py", import.meta.url));

export async function readStats(sessionID, signal) {
  const database = process.env.OPENCODE_DB;
  const run = process.env.VGAR_STATS_RUN || (database && isAbsolute(database) ? dirname(database) : undefined);
  if (!run) throw new Error("Open OpenCode with the VGAR launcher to select its session database.");
  const config = JSON.parse(await readFile(join(run, "policy-config.json"), "utf8"));
  const python = process.env.VGAR_STATS_PYTHON || config.mcp_python;
  if (!python || !isAbsolute(python)) throw new Error("Telemetry Python is missing from the VGAR profile.");
  const { stdout } = await execute(python, ["-B", backend, "--run", run, "--session-id", sessionID], {
    windowsHide: true, timeout: 10000, maxBuffer: 1024 * 1024, signal,
    env: { ...process.env, PYTHONUTF8: "1", PYTHONDONTWRITEBYTECODE: "1" },
  });
  return JSON.parse(stdout.trim());
}
