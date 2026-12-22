import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

export function resolveSidecarPythonCommand(platform, desktopRoot, existsFn = existsSync) {
  const windows = platform === "win32";
  const paths = windows ? path.win32 : path.posix;
  const venv = paths.join(desktopRoot, "..", "backend", ".venv");
  const python = windows ? paths.join(venv, "Scripts", "python.exe") : paths.join(venv, "bin", "python");
  if (existsFn(python)) return python;
  return windows ? "python" : "python3";
}

const scriptPath = fileURLToPath(import.meta.url);
if (process.argv[1] && path.resolve(process.argv[1]) === scriptPath) {
  const desktopRoot = path.resolve(path.dirname(scriptPath), "..");
  const python = resolveSidecarPythonCommand(process.platform, desktopRoot);
  const result = spawnSync(
    python,
    ["../scripts/build_python_sidecar.py", "--output-dir", "resources/python-sidecar", ...process.argv.slice(2)],
    { cwd: desktopRoot, stdio: "inherit" },
  );
  if (result.error) throw result.error;
  process.exitCode = result.status ?? 1;
}
