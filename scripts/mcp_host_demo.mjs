// A one-shot, model-free MCP host for RelyAssist. No project files are read by Node.
import { spawn } from "node:child_process";
import { isAbsolute, join } from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";

const repo = fileURLToPath(new URL("../", import.meta.url));
const defaultQuery = `我在 Python 项目里用 LangGraph，想让同一张图在不同调用时接收不同的 llm 名称。
照着示例写 builder = StateGraph(State, context_schema=Context)，报错
TypeError: StateGraph.__init__() got an unexpected keyword argument 'context_schema'
请检查这个项目用的依赖版本，不升级，应该怎样改？请引用适用于本项目的官方文档，
给一段可以直接运行的最小 Python 完整代码，展示建图、invoke 传入和节点读取。
不用外部模型或网络，用同一张图分别传 'alpha' 和 'beta'，输出各次节点实际读到的名称。`;

async function run(project, query = defaultQuery) {
  if (!project || !isAbsolute(project) || !query.trim() || process.argv.length > 4) {
    throw new Error("Usage: node scripts/mcp_host_demo.mjs <absolute-project-dir> [question]");
  }
  const python = process.env.RELYASSIST_PYTHON ||
    join(repo, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
  const env = {};
  for (const key of ["PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR"]) {
    if (process.env[key]) env[key] = process.env[key];
  }
  const server = spawn(python, ["-I", "-B", "-m", "relyassist.mcp_server", "--project", project],
    { cwd: repo, env, stdio: ["pipe", "pipe", "inherit"], windowsHide: true });
  const closed = new Promise(resolve => server.once("close", resolve));
  let fault;
  const abort = err => {
    fault ??= err;
    server.kill("SIGKILL");
  };
  server.once("error", abort);
  server.stdin.on("error", abort);
  server.stdout.on("error", abort);
  const timeout = setTimeout(() => abort(new Error("MCP request timed out")), 30_000);
  const lines = createInterface({ input: server.stdout, crlfDelay: Infinity });
  const replies = lines[Symbol.asyncIterator]();
  const send = body => server.stdin.write(JSON.stringify({ jsonrpc: "2.0", ...body }) + "\n");

  // Only one outstanding request. Ignore notifications while waiting for its reply.
  async function request(id, method, params) {
    send({ id, method, params });
    while (true) {
      const { value, done } = await replies.next();
      if (done) throw fault ?? new Error("MCP server closed during " + method);
      const reply = JSON.parse(value);
      if (reply.method && reply.id === undefined) continue;
      if (reply.jsonrpc !== "2.0" || reply.id !== id || !reply.result || reply.error) {
        throw new Error(method + " failed: " + (reply.error?.message ?? "unexpected reply"));
      }
      return reply.result;
    }
  }

  try {
    const revision = "2025-11-25";
    const { protocolVersion, capabilities } = await request(1, "initialize", {
      protocolVersion: revision, capabilities: {}, clientInfo: { name: "node-docs-demo", version: "1.0" }
    });
    if (protocolVersion !== revision || !capabilities?.tools) throw new Error("Incompatible MCP server");
    send({ method: "notifications/initialized" });
    const listing = await request(2, "tools/list", {});
    const tools = listing.tools.map(t => t.name);
    if (tools.length !== 1 || tools[0] !== "search_project_docs" || listing.nextCursor) {
      throw new Error("Expected only search_project_docs in project mode");
    }
    const { isError, structuredContent } = await request(3, "tools/call", {
      name: tools[0], arguments: { query, package: "langgraph" }
    });
    if (isError || !["evidence", "clarification", "error"].includes(structuredContent?.status)) {
      throw new Error("Tool failed or returned an invalid structured response");
    }
    return { protocolVersion, tools, structuredContent };
  } finally {
    clearTimeout(timeout);
    server.stdin.end();
    const forceClose = setTimeout(() => server.kill("SIGKILL"), 2000);
    await closed;
    clearTimeout(forceClose);
    lines.close();
  }
}

try {
  const result = await run(...process.argv.slice(2));
  console.log(JSON.stringify(result, null, 2));
  if (result.structuredContent.status === "error") process.exitCode = 1;
} catch (err) {
  console.error(err.message);
  process.exitCode = 1;
}
