import { apiPython, apiRoot, apiRuntimeEnv, ensureApiEnvironment, ensureEnvFile } from "./lib/dev-utils.mjs";
import { spawn } from "node:child_process";

async function main() {
  ensureEnvFile();
  await ensureApiEnvironment();

  const child = spawn(apiPython, ["-m", "uvicorn", "main:app", "--reload", "--host", "0.0.0.0", "--port", "8000"], {
    cwd: apiRoot,
    env: apiRuntimeEnv(),
    stdio: "inherit",
    shell: false
  });

  child.on("close", (code) => process.exit(code ?? 0));
}

main().catch((error) => {
  process.stderr.write(`${error.message}\n`);
  process.exit(1);
});
