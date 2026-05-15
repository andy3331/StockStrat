import { spawn } from "node:child_process";

import {
  apiPython,
  apiRoot,
  apiRuntimeEnv,
  ensureApiEnvironment,
  ensureDockerServices,
  ensureEnvFile,
  repoRoot,
  spawnPersistent
} from "./lib/dev-utils.mjs";

async function waitForApiReady(url, timeoutMs = 30000) {
  const start = Date.now();

  while (Date.now() - start < timeoutMs) {
    try {
      const response = await fetch(url);
      if (response.ok) {
        return;
      }
    } catch {
      // API is still starting.
    }

    await new Promise((resolve) => setTimeout(resolve, 500));
  }

  throw new Error(`API did not become ready within ${timeoutMs / 1000} seconds.`);
}

async function main() {
  ensureEnvFile();
  await ensureDockerServices();
  await ensureApiEnvironment();

  const api = spawnPersistent(apiPython, ["-m", "uvicorn", "main:app", "--reload", "--host", "0.0.0.0", "--port", "8000"], {
    cwd: apiRoot,
    env: apiRuntimeEnv(),
    label: "api"
  });

  await waitForApiReady("http://127.0.0.1:8000/health");

  const web = spawnPersistent("npm", ["run", "dev", "--workspace", "web"], {
    cwd: repoRoot,
    env: process.env,
    label: "web"
  });

  const children = [api, web];

  const shutdown = () => {
    for (const child of children) {
      if (!child.killed) {
        child.kill("SIGINT");
      }
    }
  };

  process.on("SIGINT", shutdown);
  process.on("SIGTERM", shutdown);

  for (const child of children) {
    child.on("close", (code) => {
      shutdown();
      process.exit(code ?? 0);
    });
  }
}

main().catch((error) => {
  process.stderr.write(`${error.message}\n`);
  process.exit(1);
});
