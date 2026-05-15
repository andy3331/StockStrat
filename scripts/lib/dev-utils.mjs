import { spawn } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";

const currentFilePath = fileURLToPath(import.meta.url);
export const repoRoot = path.resolve(path.dirname(currentFilePath), "..", "..");
export const apiRoot = path.join(repoRoot, "apps", "api");
export const apiVenvRoot = path.join(apiRoot, ".venv");
export const apiPython = path.join(apiVenvRoot, "Scripts", "python.exe");
export const apiSitePackages = path.join(apiVenvRoot, "Lib", "site-packages");
export const apiRequirements = path.join(apiRoot, "requirements.txt");
export const apiStampFile = path.join(apiVenvRoot, ".requirements.stamp");
export const envExample = path.join(repoRoot, ".env.example");
export const envFile = path.join(repoRoot, ".env");

function resolveExecutable(command) {
  if (process.platform === "win32" && command === "npm") {
    return "cmd.exe";
  }
  return command;
}

function resolveArgs(command, args) {
  if (process.platform === "win32" && command === "npm") {
    return ["/d", "/s", "/c", "npm", ...args];
  }
  return args;
}

function log(message) {
  process.stdout.write(`${message}\n`);
}

export async function runCommand(command, args, options = {}) {
  const {
    cwd = repoRoot,
    env = process.env,
    label,
    allowFailure = false
  } = options;

  return new Promise((resolve, reject) => {
    const executable = resolveExecutable(command);
    const resolvedArgs = resolveArgs(command, args);
    const child = spawn(executable, resolvedArgs, {
      cwd,
      env,
      stdio: "pipe",
      shell: false
    });

    const prefix = label ? `[${label}] ` : "";
    child.stdout.on("data", (chunk) => process.stdout.write(prefix + chunk.toString().replace(/\n/g, `\n${prefix}`).replace(new RegExp(`${prefix}$`), "")));
    child.stderr.on("data", (chunk) => process.stderr.write(prefix + chunk.toString().replace(/\n/g, `\n${prefix}`).replace(new RegExp(`${prefix}$`), "")));

    child.on("error", (error) => {
      if (error && error.code === "ENOENT") {
        reject(new Error(`Required command not found: ${executable}. Make sure it is installed and available on your PATH.`));
        return;
      }
      reject(error);
    });
    child.on("close", (code) => {
      if (code === 0 || allowFailure) {
        resolve(code ?? 0);
        return;
      }
      reject(new Error(`${executable} ${resolvedArgs.join(" ")} exited with code ${code}`));
    });
  });
}

export function spawnPersistent(command, args, options = {}) {
  const {
    cwd = repoRoot,
    env = process.env,
    label
  } = options;

  const executable = resolveExecutable(command);
  const resolvedArgs = resolveArgs(command, args);
  const child = spawn(executable, resolvedArgs, {
    cwd,
    env,
    stdio: "pipe",
    shell: false
  });

  const prefix = label ? `[${label}] ` : "";
  child.stdout.on("data", (chunk) => process.stdout.write(prefix + chunk.toString().replace(/\n/g, `\n${prefix}`).replace(new RegExp(`${prefix}$`), "")));
  child.stderr.on("data", (chunk) => process.stderr.write(prefix + chunk.toString().replace(/\n/g, `\n${prefix}`).replace(new RegExp(`${prefix}$`), "")));
  child.on("error", (error) => {
    if (error && error.code === "ENOENT") {
      process.stderr.write(`${prefix}Required command not found: ${executable}. Make sure it is installed and available on your PATH.\n`);
      process.exit(1);
    }
    process.stderr.write(`${prefix}${error.message}\n`);
    process.exit(1);
  });

  return child;
}

export function ensureEnvFile() {
  if (!existsSync(envFile) && existsSync(envExample)) {
    copyFileSync(envExample, envFile);
    log("Created .env from .env.example. Add your Alpaca keys before relying on real market data.");
  }
}

export async function ensureDockerServices() {
  try {
    await runCommand("docker", ["info"], { cwd: repoRoot, label: "infra" });
  } catch {
    throw new Error(
      "Docker Desktop does not appear to be running. Start Docker Desktop, wait for the engine to finish starting, then run `npm run dev` again.",
    );
  }

  await runCommand("docker", ["compose", "up", "-d"], { cwd: repoRoot, label: "infra" });
}

export async function ensureApiEnvironment() {
  ensureTempDir();

  if (!existsSync(apiPython)) {
    log("Creating API virtual environment...");
    try {
      await runCommand("python", ["-m", "venv", ".venv"], {
        cwd: apiRoot,
        env: { ...process.env, TEMP: path.join(apiRoot, ".tmp"), TMP: path.join(apiRoot, ".tmp") },
        label: "api-setup",
        allowFailure: true
      });
    } catch {
      // If venv partially succeeds on this machine, we still verify the python.exe below.
    }
  }

  if (!existsSync(apiPython)) {
    throw new Error("API virtual environment could not be prepared. Missing apps/api/.venv/Scripts/python.exe.");
  }

  mkdirSync(apiSitePackages, { recursive: true });
  const requirementsBody = readFileSync(apiRequirements, "utf8");
  const installedStamp = existsSync(apiStampFile) ? readFileSync(apiStampFile, "utf8") : "";

  if (requirementsBody !== installedStamp) {
    log("Installing or refreshing API dependencies...");
    await runCommand("python", ["-m", "pip", "install", "--target", ".venv\\Lib\\site-packages", "-r", "requirements.txt"], {
      cwd: apiRoot,
      label: "api-setup"
    });
    writeFileSync(apiStampFile, requirementsBody, "utf8");
  }
}

export function ensureTempDir() {
  mkdirSync(path.join(apiRoot, ".tmp"), { recursive: true });
}

export function apiRuntimeEnv() {
  const tempDir = path.join(apiRoot, ".tmp");
  return {
    ...process.env,
    TEMP: tempDir,
    TMP: tempDir
  };
}
