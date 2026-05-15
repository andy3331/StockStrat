import { apiPython, apiRoot, apiRuntimeEnv, ensureApiEnvironment } from "./lib/dev-utils.mjs";
import { spawn } from "node:child_process";

async function main() {
  await ensureApiEnvironment();

  const child = spawn(apiPython, ["-m", "pytest", "tests", "--basetemp=.pytest-temp"], {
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
