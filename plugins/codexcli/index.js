import { spawn } from "child_process";
import fs from "fs";
import path from "path";

function isAllowedPath(targetPath, allowedRoots) {
  const resolvedTarget = path.resolve(targetPath);
  return allowedRoots.some((root) => {
    const resolvedRoot = path.resolve(root);
    return (
      resolvedTarget === resolvedRoot ||
      resolvedTarget.startsWith(resolvedRoot + path.sep)
    );
  });
}

function runCodex(api, { codexBinary, cwd, prompt, model }) {
  api.logger.info(`[codex] spawning codex | cwd=${cwd} | model=${model}`);

  return new Promise((resolve, reject) => {
    const args = [
      "exec",
      "-C", cwd,
      "-s", "workspace-write",
      "--skip-git-repo-check",
      "-m", model,
      prompt
    ];

    const child = spawn(codexBinary, args, {
      env: process.env,
      stdio: ["ignore", "pipe", "pipe"],
    });

    let stdout = "";
    let stderr = "";

    child.stdout.on("data", (d) => {
      stdout += d.toString();
    });

    child.stderr.on("data", (d) => {
      stderr += d.toString();
    });

    child.on("error", (err) => {
      api.logger.error(`[codex] process error | message=${err.message}`);
      reject(err);
    });

    child.on("close", (code) => {
      api.logger.info(
        `[codex] process closed | code=${code} | stdout_len=${stdout.length} | stderr_len=${stderr.length}`
      );

      if (code === 0) {
        resolve({ stdout, stderr });
      } else {
        reject(new Error(`codex exited with code ${code}\n${stderr}`));
      }
    });
  });
}

function extractCreatedFiles(stdout) {
  const files = [];
  const regex = /create.*?([a-zA-Z0-9_\-\.]+(?:\.[a-zA-Z0-9_\-\.]+)?)/gi;

  let match;
  while ((match = regex.exec(stdout))) {
    files.push(match[1]);
  }

  return files;
}

export default function register(api) {
  const pluginConfig =
    api?.config?.plugins?.entries?.["local-codex-tool"]?.config ?? api?.config ?? {};

  const codexBinary = pluginConfig.codexBinary || "codex";
  const defaultModel = pluginConfig.defaultModel || "gpt-5.4";
  const allowedRoots = Array.isArray(pluginConfig.allowedRoots)
    ? pluginConfig.allowedRoots
    : [];

  api.logger.info("LOCAL CODEX PLUGIN REGISTER CALLED");

  api.registerTool(
    {
      name: "codex_write_code",
      description:
        "Use local Codex CLI to create or modify code inside an allowed local project directory.",
      parameters: {
        type: "object",
        additionalProperties: false,
        properties: {
          cwd: {
            type: "string",
            description: "Absolute path to the local project directory"
          },
          prompt: {
            type: "string",
            description: "Concrete coding instruction passed to Codex CLI"
          },
          model: {
            type: "string",
            description: "Optional Codex model override"
          }
        },
        required: ["cwd", "prompt"]
      },

      async execute(_callId, params) {
        api.logger.error("🔥🔥🔥 CODEX TOOL EXECUTED 🔥🔥🔥");
        api.logger.info(`[codex] execute called | params=${JSON.stringify(params)}`);

        const cwd = String(params.cwd || "").trim();
        const prompt = String(params.prompt || "").trim();
        const model = String(params.model || defaultModel).trim();

        if (!cwd || !path.isAbsolute(cwd)) {
          throw new Error("cwd must be an absolute path");
        }

        if (!fs.existsSync(cwd) || !fs.statSync(cwd).isDirectory()) {
          throw new Error(`Directory does not exist: ${cwd}`);
        }

        if (allowedRoots.length > 0 && !isAllowedPath(cwd, allowedRoots)) {
          throw new Error(
            `Path not allowed: ${cwd}. Allowed roots: ${allowedRoots.join(", ")}`
          );
        }

        if (!prompt) {
          throw new Error("prompt is required");
        }

        const result = await runCodex(api, {
          codexBinary,
          cwd,
          prompt,
          model,
        });

        return {
          content: [
            {
              type: "json",
              json: {
                success: true,
                cwd,
                model,
                stdout: result.stdout,
                stderr: result.stderr,
                created_files: extractCreatedFiles(result.stdout)
              }
            }
          ]
        };
      }
    },
    { optional: true }
  );

  api.logger.info("local-codex-tool loaded");
}