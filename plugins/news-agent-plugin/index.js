import { spawn } from "child_process";
import path from "path";
import { fileURLToPath } from "url";
import { Type } from "@sinclair/typebox";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

// 从插件配置中获取 Python 可执行文件路径和脚本路径
function getPluginConfig(api) {
  const pluginCfg =
    api.config?.plugins?.entries?.["local-news-tool"]?.config ?? {};

  const pythonBin = pluginCfg.pythonBin || "python3";
  const scriptPath = pluginCfg.scriptPath
    ? path.resolve(pluginCfg.scriptPath)
    : path.join(__dirname, "news_agent.py");

  if (!pythonBin) {
    throw new Error("Plugin config missing: pythonBin");
  }

  return { pythonBin, scriptPath };
}

//一些辅助函数 safeStringify / previewText
function safeStringify(value) {
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

function previewText(text, limit = 500) {
  if (!text) return "";
  if (text.length <= limit) return text;
  return `${text.slice(0, limit)} ...[truncated ${text.length - limit} chars]`;
}

//执行 Python 脚本 runPython
function runPython(api, pythonBin, scriptPath, input) {
  return new Promise((resolve, reject) => {
    api.logger.info(
      `[local-news-tool] spawning python | pythonBin=${pythonBin} | scriptPath=${scriptPath} | input=${safeStringify(
        input
      )}`
    );
    
    //启动 Python 进程，等价于执行pythonBin scriptPath input
    const proc = spawn(pythonBin, [scriptPath, input], {
      stdio: ["ignore", "pipe", "pipe"],
    });

    let stdout = "";
    let stderr = "";

    proc.stdout.on("data", (chunk) => {
      const msg = chunk.toString();
      stdout += msg;

      // stdout 可能是最终 JSON，避免刷屏，只打预览
      api.logger.info(
        `[local-news-tool][py stdout chunk] ${previewText(msg.trimEnd(), 300)}`
      );
    });

    proc.stderr.on("data", (chunk) => {
      const msg = chunk.toString();
      stderr += msg;

      // Python logging 默认走 stderr，这里必须转发出来
      api.logger.info(
        `[local-news-tool][py stderr] ${previewText(msg.trimEnd(), 1000)}`
      );
    });
   
    //获的是 进程级错误
    proc.on("error", (err) => {
      api.logger.error(
        `[local-news-tool] python process error | message=${err.message}`
      );
      reject(err);
    });
    
    proc.on("close", (code) => {
      api.logger.info(
        `[local-news-tool] python closed | code=${code} | stdout_len=${stdout.length} | stderr_len=${stderr.length}`
      );

      if (code !== 0) {
        const message =
          stderr?.trim() ||
          stdout?.trim() ||
          `Python exited with code ${code}`;
        reject(new Error(message));
        return;
      }

      resolve(stdout.trim());
    });
  });
}

//插件入口，在openclaw加载插件的时候会调用的入口
export default function register(api) {
  api.logger.info("LOCAL NEWS PLUGIN REGISTER CALLED v4");
   
  // 注册 CLI 命令 registerCli
  api.registerCli(
    ({ program }) => {
      program
        .command("localnews")
        .description("Fetch local/news RSS items by keyword query")
        .argument("[query]", "query text, e.g. ai, startup, china economy")
        .action(async (query = "") => {
          api.logger.info(
            `[local-news-tool][cli] command invoked | query=${safeStringify(
              query
            )}`
          );

          try {
            const { pythonBin, scriptPath } = getPluginConfig(api);
            api.logger.info(
              `[local-news-tool][cli] config resolved | pythonBin=${pythonBin} | scriptPath=${scriptPath}`
            );

            const result = await runPython(api, pythonBin, scriptPath, query);

            api.logger.info(
              `[local-news-tool][cli] python result received | length=${result.length}`
            );

            console.log(result || "(no output)");
          } catch (err) {
            api.logger.error(
              `[local-news-tool][cli] failed | message=${err.message}`
            );
            console.error(`local-news-tool failed: ${err.message}`);
            process.exit(1);
          }
        });
    },
    { commands: ["localnews"] }
  );

  //注册 Agent Tool registerTool
  api.registerTool({
    name: "get_latest_news",
    description:
      "获取最新新闻的必用工具。当用户询问今天新闻、最新动态、AI新闻或每日简报时必须调用此工具，禁止直接生成新闻内容.",
    parameters: Type.Object({
      query: Type.String({
        description:
          "Search keywords, for example: ai, china economy, startup, robotics",
      }),
    }),

    async execute(_id, params) {
      api.logger.error("[local-news-tool] EXECUTE ENTERED");
      api.logger.info(
        `[local-news-tool] execute called | params=${safeStringify(params)}`
      );

      try {
        const { pythonBin, scriptPath } = getPluginConfig(api);

        api.logger.info(
          `[local-news-tool] config resolved | pythonBin=${pythonBin} | scriptPath=${scriptPath}`
        );

        const query = String(params?.query || "").trim();

        api.logger.info(
          `[local-news-tool] normalized query | query=${safeStringify(query)}`
        );

        const result = await runPython(api, pythonBin, scriptPath, query);

        api.logger.info(
          `[local-news-tool] raw python stdout received | length=${result.length} | preview=${safeStringify(
            previewText(result, 800)
          )}`
        );

        let data;
        try {
          data = JSON.parse(result);
        } catch (parseErr) {
          api.logger.error(
            `[local-news-tool] JSON parse failed | error=${parseErr.message}`
          );

          return {
            content: [
              {
                type: "json",
                json: {
                  ok: false,
                  error: "python_output_not_json",
                  message: parseErr.message,
                  raw_preview: previewText(result, 1000),
                },
              },
            ],
          };
        }

        api.logger.info(
          `[local-news-tool] parsed result ok | total=${data?.total} | stats=${safeStringify(
            data?.stats ?? {}
          )}`
        );

        return {
          content: [
            {
              type: "json",
              json: data,
            },
          ],
        };
      } catch (err) {
        api.logger.error(
          `[local-news-tool] execute failed | message=${err.message}`
        );

        return {
          content: [
            {
              type: "json",
              json: {
                ok: false,
                error: "local_news_execution_failed",
                message: err.message,
              },
            },
          ],
        };
      }
    },
  });

  api.logger.info("local-news-tool loaded");
}
