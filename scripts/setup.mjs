import { ensureApiEnvironment, ensureDockerServices, ensureEnvFile } from "./lib/dev-utils.mjs";

async function main() {
  ensureEnvFile();
  await ensureDockerServices();
  await ensureApiEnvironment();
  process.stdout.write("Setup complete. Run `npm run dev` to start the full stack.\n");
}

main().catch((error) => {
  process.stderr.write(`${error.message}\n`);
  process.exit(1);
});
