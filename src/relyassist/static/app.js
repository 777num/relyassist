"use strict";

// No remote scripts and no HTML rendering of model, source or user content.
const $ = (id) => document.getElementById(id);
const state = {
  project: localStorage.getItem("relyassist.project") || "default",
  thread: null,
  run: null,
  busy: false,
  controller: null,
  citations: [],
  config: {},
  versions: [],
  projectPath: "",
  renderTimer: null,
};
const statusNames = {
  answered: "已回答", clarification: "需要补充", refused: "证据不足", error: "执行失败", cancelled: "已取消",
};

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = String(text);
  return node;
}

function notice(message) {
  $("alert").textContent = message || "";
  $("alert").hidden = !message;
}

function toast(message) {
  $("toast").textContent = message;
  $("toast").hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { $("toast").hidden = true; }, 2500);
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
  });
  if (!response.ok) {
    let message = `请求失败（${response.status}）`;
    try {
      const error = await response.json();
      message = typeof error.detail === "string" ? error.detail : error.message || message;
      if (Array.isArray(error.detail)) message = error.detail.map((x) => x.msg || "参数无效").join("；");
    } catch { /* Preserve HTTP error when the body is not JSON. */ }
    throw new Error(message);
  }
  if (response.status === 204) return null;
  return response.json();
}

function nearBottom() {
  const box = $("chat-scroll");
  return box.scrollHeight - box.scrollTop - box.clientHeight < 140;
}

function scrollBottom(force = false) {
  if (force || nearBottom()) $("chat-scroll").scrollTop = $("chat-scroll").scrollHeight;
}

function showEvidence(open) {
  document.querySelector(".shell").classList.toggle("evidence-hidden", !open);
  $("evidence-toggle").setAttribute("aria-expanded", String(open));
}

function setMenu(open) {
  document.querySelector(".shell").classList.toggle("menu-open", open);
  $("sidebar-backdrop").hidden = !open;
  $("menu-button").setAttribute("aria-expanded", String(open));
}

function safeUrl(value) {
  try {
    const url = new URL(value);
    return ["https:", "http:"].includes(url.protocol) ? url.href : null;
  } catch { return null; }
}

function selectCitation(id) {
  showEvidence(true);
  document.querySelectorAll(".citation-card").forEach((card) => {
    card.classList.toggle("selected", card.dataset.citationId === id);
  });
  const card = Array.from($("citations").children).find((item) => item.dataset.citationId === id);
  if (card) card.scrollIntoView({ block: "nearest", behavior: "smooth" });
  else toast("这条引用的来源信息尚未到达");
}

function appendInline(parent, text, citations) {
  const pattern = /(`[^`\n]+`|\*\*[^*\n]+\*\*|\[(?:S)?\d+\])/g;
  let cursor = 0;
  for (const match of text.matchAll(pattern)) {
    parent.append(document.createTextNode(text.slice(cursor, match.index)));
    const part = match[0];
    if (part.startsWith("`")) parent.append(el("code", "", part.slice(1, -1)));
    else if (part.startsWith("**")) parent.append(el("strong", "", part.slice(2, -2)));
    else {
      const id = part.slice(1, -1);
      const citation = citations.find((item) => item.id === id || item.id === `S${id}`);
      if (citation) {
        const button = el("button", "citation-link", part);
        button.type = "button";
        button.title = citation.title || "查看引用";
        button.setAttribute("aria-label", `查看引用 ${id}`);
        button.addEventListener("click", () => {
          renderCitations(citations);
          selectCitation(citation.id);
        });
        parent.append(button);
      } else parent.append(document.createTextNode(part));
    }
    cursor = match.index + part.length;
  }
  parent.append(document.createTextNode(text.slice(cursor)));
}

function renderText(container, text, citations = []) {
  container.replaceChildren();
  const lines = String(text || "").split("\n");
  let index = 0;
  while (index < lines.length) {
    const line = lines[index];
    if (line.trim().startsWith("```")) {
      const language = line.trim().slice(3).trim();
      const body = [];
      index += 1;
      while (index < lines.length && !lines[index].trim().startsWith("```")) body.push(lines[index++]);
      const wrapper = el("div", "code-block");
      const heading = el("div", "code-heading");
      heading.append(el("span", "", language || "code"));
      const copy = el("button", "", "复制");
      copy.type = "button";
      copy.addEventListener("click", () => copyText(body.join("\n")));
      heading.append(copy);
      const pre = el("pre");
      pre.append(el("code", "", body.join("\n")));
      wrapper.append(heading, pre);
      container.append(wrapper);
      index += 1;
    } else if (/^#{1,4}\s+/.test(line)) {
      const heading = el("h3");
      appendInline(heading, line.replace(/^#{1,4}\s+/, ""), citations);
      container.append(heading);
      index += 1;
    } else if (/^\s*[-*]\s+/.test(line) || /^\s*\d+[.)]\s+/.test(line)) {
      const ordered = /^\s*\d/.test(line);
      const list = el(ordered ? "ol" : "ul");
      const matcher = ordered ? /^\s*\d+[.)]\s+/ : /^\s*[-*]\s+/;
      while (index < lines.length && matcher.test(lines[index])) {
        const item = el("li");
        appendInline(item, lines[index].replace(matcher, ""), citations);
        list.append(item);
        index += 1;
      }
      container.append(list);
    } else if (line.trim() === "") index += 1;
    else {
      const paragraph = [];
      while (index < lines.length && lines[index].trim() && !/^```|^#{1,4}\s|^\s*[-*]\s|^\s*\d+[.)]\s/.test(lines[index])) paragraph.push(lines[index++]);
      // A malformed Markdown marker should still make progress.
      if (!paragraph.length) paragraph.push(lines[index++]);
      const p = el("p");
      appendInline(p, paragraph.join("\n"), citations);
      container.append(p);
    }
  }
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    toast("已复制");
  } catch { toast("浏览器未允许复制，请直接选择文本复制"); }
}

function createMessage(role, text = "") {
  $("welcome").hidden = true;
  const article = el("article", `message ${role}`);
  const avatar = el("div", "avatar", role === "user" ? "你" : "R");
  avatar.setAttribute("aria-hidden", "true");
  const content = el("div", "message-content");
  const label = el("div", "message-label", role === "user" ? "你" : "RelyAssist");
  const body = el("div", "message-body");
  content.append(label, body);
  article.append(avatar, content);
  $("messages").append(article);
  if (role === "user") body.append(el("p", "", text));
  else renderText(body, text);
  return { article, content, label, body, text };
}

function finishMessage(view, result) {
  view.text = result.answer || view.text || "本次执行未返回回答。";
  view.body.classList.remove("streaming-cursor");
  renderText(view.body, view.text, result.citations || []);
  const oldStatus = view.label.querySelector(".message-status");
  if (oldStatus) oldStatus.remove();
  view.label.append(el("span", `message-status ${result.status || ""}`, statusNames[result.status] || "已完成"));
  const actions = el("div", "message-actions");
  const copy = el("button", "", "复制回答");
  copy.type = "button";
  copy.addEventListener("click", () => copyText(view.text));
  actions.append(copy);
  if (result.citations?.length) {
    const sources = el("button", "", `${result.citations.length} 条证据`);
    sources.type = "button";
    sources.addEventListener("click", () => { renderCitations(result.citations); showEvidence(true); });
    actions.append(sources);
  }
  if (result.run_id) {
    const trace = el("button", "", "执行记录");
    trace.type = "button";
    trace.addEventListener("click", () => showTrace(result.run_id));
    actions.append(trace);
  }
  const metrics = [];
  if (result.model_calls) metrics.push(`${result.model_calls} 次模型调用`);
  if (result.tool_calls) metrics.push(`${result.tool_calls} 次工具调用`);
  const usage = result.usage || {};
  const tokens = usage.total_tokens || (usage.input_tokens && usage.output_tokens ? usage.input_tokens + usage.output_tokens : null);
  if (tokens) metrics.push(`${Number(tokens).toLocaleString()} tokens`);
  if (metrics.length) actions.append(el("span", "message-metrics", metrics.join(" · ")));
  view.content.append(actions);
  if (result.warnings?.length) view.content.append(el("div", "message-warnings", result.warnings.join("；")));
}

function renderCitations(citations = []) {
  state.citations = citations;
  $("evidence-count").textContent = citations.length;
  $("evidence-empty").hidden = citations.length > 0;
  $("citations").replaceChildren();
  for (const citation of citations) {
    const card = el("article", "citation-card");
    card.dataset.citationId = citation.id;
    const heading = el("div", "citation-card-title");
    heading.append(el("span", "citation-number", citation.id), el("h3", "", citation.title));
    const tags = el("div", "citation-tags");
    if (citation.package) tags.append(el("span", "", citation.package));
    tags.append(el("span", "", citation.version_scope || "适用版本未声明"));
    if (citation.snapshot_id) tags.append(el("span", "", `快照 ${citation.snapshot_id}`));
    card.append(heading, el("div", "citation-excerpt", citation.excerpt), tags);
    const url = safeUrl(citation.source_url);
    if (url) {
      const link = el("a", "", "打开原始资料 ↗");
      link.href = url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      card.append(link);
    }
    $("citations").append(card);
  }
}

function updateContext(result) {
  const environment = result.environment || {};
  const packageName = environment.package || environment.framework || "";
  const version = environment.version || environment.resolved_version || "";
  const parts = [packageName, version].filter(Boolean);
  $("conversation-context").textContent = parts.length ? `当前环境：${parts.join(" ")}` : "答案将附带可查看的来源";
  const summary = $("run-summary");
  summary.replaceChildren();
  summary.hidden = !result.run_id;
  if (result.run_id) {
    summary.append(el("div", "", `本次状态：${statusNames[result.status] || result.status}`));
    if (parts.length) summary.append(el("div", "", `项目环境：${parts.join(" ")}`));
    summary.append(el("div", "", `运行记录：${result.run_id.slice(0, 12)}`));
    const button = el("button", "", "查看执行过程 ↗");
    button.type = "button";
    button.addEventListener("click", () => showTrace(result.run_id));
    summary.append(button);
  }
}

function inheritEnvironment() {
  // These controls are overrides for the next request. Once applied, the
  // server's persisted environment owns follow-ups and natural-language fixes.
  $("package").value = "";
  $("version").value = "";
  updateVersions();
}

async function showTrace(runId) {
  $("trace-content").textContent = "正在读取执行记录…";
  $("trace-dialog").showModal();
  try {
    const trace = await api(`/api/runs/${encodeURIComponent(runId)}?project_id=${encodeURIComponent(state.project)}`);
    $("trace-content").textContent = JSON.stringify(trace, null, 2);
  } catch (error) { $("trace-content").textContent = error.message; }
}

async function loadThreads() {
  const project = state.project;
  const data = await api(`/api/threads?project_id=${encodeURIComponent(project)}`);
  if (project !== state.project) return;
  const threads = data.threads || [];
  $("thread-list").replaceChildren();
  if (!threads.length) $("thread-list").append(el("p", "empty-hint", "尚无会话。提出第一个问题，开始记录你的开发上下文。"));
  for (const thread of threads) {
    const button = el("button", `thread-item${thread.id === state.thread ? " active" : ""}`);
    button.type = "button";
    button.append(el("span", "", thread.title || "未命名会话"));
    button.title = thread.title || "未命名会话";
    button.addEventListener("click", () => loadThread(thread.id));
    $("thread-list").append(button);
  }
}

function setProjectPath(value) {
  state.projectPath = value || "";
  $("project-path").value = state.projectPath;
  $("environment-button").classList.toggle("active", !!state.projectPath);
  $("environment-button").title = state.projectPath || "设置可读取的项目路径";
}

async function loadThread(id) {
  if (state.busy) { toast("请先停止当前执行"); return; }
  notice("");
  try {
    const project = state.project;
    const data = await api(`/api/threads/${encodeURIComponent(id)}?project_id=${encodeURIComponent(project)}`);
    if (project !== state.project) return;
    state.thread = id;
    setProjectPath(data.thread?.state?.environment?.project_path);
    inheritEnvironment();
    $("thread-title").textContent = data.thread?.title || "会话记录";
    $("messages").replaceChildren();
    renderCitations([]);
    $("run-summary").hidden = true;
    $("welcome").hidden = (data.messages || []).length > 0;
    for (const message of data.messages || []) {
      const role = message.role || message.type;
      if (!["user", "human", "assistant", "ai"].includes(role)) continue;
      const isUser = ["user", "human"].includes(role);
      const response = message.response || message;
      const text = message.content || response.answer || "";
      const view = createMessage(isUser ? "user" : "assistant", text);
      if (!isUser) {
        finishMessage(view, { ...response, answer: text });
        renderCitations(response.citations || []);
        updateContext(response);
      }
    }
    await loadThreads();
    setMenu(false);
    scrollBottom(true);
  } catch (error) { notice(error.message); }
}

function newThread() {
  if (state.busy) { toast("请先停止当前执行"); return; }
  state.thread = null;
  state.run = null;
  setProjectPath("");
  inheritEnvironment();
  $("thread-title").textContent = "新的会话";
  $("messages").replaceChildren();
  $("welcome").hidden = false;
  $("run-summary").hidden = true;
  $("conversation-context").textContent = "答案将附带可查看的来源";
  renderCitations([]);
  notice("");
  document.querySelectorAll(".thread-item").forEach((item) => item.classList.remove("active"));
  setMenu(false);
  $("message").focus();
}

function setBusy(busy) {
  state.busy = busy;
  $("send-button").hidden = busy;
  $("stop-button").hidden = !busy;
  $("execution-status").hidden = !busy;
  $("message").disabled = busy;
  for (const id of ["project-id", "package", "version", "retrieval-mode"]) $(id).disabled = busy;
}

function executionLabel(text) { $("execution-label").textContent = text; }

async function consumeEvents(response, receive) {
  if (!response.body) throw new Error("浏览器无法读取流式响应");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let eventName = "message";
  let dataLines = [];
  const dispatch = () => {
    if (dataLines.length) {
      const raw = dataLines.join("\n");
      let data;
      try { data = JSON.parse(raw); }
      catch { throw new Error("服务端返回了无法解析的流式事件"); }
      receive(eventName, data);
    }
    eventName = "message";
    dataLines = [];
  };
  const line = (value) => {
    if (value === "") { dispatch(); return; }
    if (value.startsWith(":")) return;
    const split = value.indexOf(":");
    const field = split < 0 ? value : value.slice(0, split);
    let body = split < 0 ? "" : value.slice(split + 1);
    if (body.startsWith(" ")) body = body.slice(1);
    if (field === "event") eventName = body;
    if (field === "data") dataLines.push(body);
  };
  try {
    while (true) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value || new Uint8Array(), { stream: !done });
      let boundary;
      while ((boundary = buffer.indexOf("\n")) >= 0) {
        line(buffer.slice(0, boundary).replace(/\r$/, ""));
        buffer = buffer.slice(boundary + 1);
      }
      if (done) break;
    }
    if (buffer) line(buffer.replace(/\r$/, ""));
    dispatch();
  } finally { reader.releaseLock(); }
}

async function submitChat(message) {
  if (state.busy || !message.trim()) return;
  notice("");
  const input = message.trim();
  createMessage("user", input);
  const view = createMessage("assistant");
  view.body.classList.add("streaming-cursor");
  if (!state.thread) $("thread-title").textContent = input.slice(0, 28);
  $("message").value = "";
  $("message").style.height = "auto";
  setBusy(true);
  executionLabel("正在确认项目环境…");
  state.controller = new AbortController();
  state.run = null;
  let resultReceived = false;
  let streamError = null;
  let currentCitations = [];
  const paint = () => {
    clearTimeout(state.renderTimer);
    renderText(view.body, view.text, currentCitations);
    scrollBottom();
  };
  scrollBottom(true);
  const payload = {
    message: input, project_id: state.project,
    thread_id: state.thread,
    package: $("package").value || null,
    version: $("version").value.trim() || null,
    project_path: state.projectPath,
    retrieval_mode: $("retrieval-mode").value,
  };
  try {
    const response = await fetch("/api/stream", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload), signal: state.controller.signal,
    });
    if (!response.ok) {
      let detail;
      try { detail = await response.json(); } catch { detail = null; }
      throw new Error(typeof detail?.detail === "string" ? detail.detail : `无法开始执行（${response.status}）`);
    }
    await consumeEvents(response, (event, data) => {
      if (event === "meta") {
        state.thread = data.thread_id || state.thread;
        state.run = data.run_id || state.run;
      } else if (event === "status") executionLabel(data.message || "正在处理…");
      else if (event === "tool") {
        const label = ["completed", "ok"].includes(data.status) ? "已完成" : data.status === "error" ? "执行失败" : "正在执行";
        executionLabel(`${label} ${data.name || "工具"}`);
      }
      else if (event === "token") {
        view.text += data.text || "";
        clearTimeout(state.renderTimer);
        state.renderTimer = setTimeout(paint, 35);
      } else if (event === "citations") {
        currentCitations = data.citations || [];
        renderCitations(currentCitations);
        paint();
      } else if (event === "result") {
        clearTimeout(state.renderTimer);
        resultReceived = true;
        state.thread = data.thread_id || state.thread;
        state.run = data.run_id || state.run;
        finishMessage(view, data);
        renderCitations(data.citations || []);
        updateContext(data);
        inheritEnvironment();
        scrollBottom();
      } else if (event === "error") streamError = data.message || data.error || "本次执行发生错误";
    });
    if (streamError && !resultReceived) throw new Error(streamError);
    if (!resultReceived) throw new Error("连接已结束，但未收到完整结果。请查看会话记录后再试。");
  } catch (error) {
    clearTimeout(state.renderTimer);
    if (!resultReceived) {
      const cancelled = error.name === "AbortError";
      finishMessage(view, {
        answer: view.text || (cancelled ? "本次执行已取消。" : error.message),
        status: cancelled ? "cancelled" : "error", citations: currentCitations,
        run_id: state.run,
        warnings: view.text ? [cancelled ? "回答未完成：执行已取消。" : error.message] : [],
      });
      if (!cancelled) notice(error.message);
    }
  } finally {
    state.controller = null;
    setBusy(false);
    $("message").focus();
    loadThreads().catch((error) => notice(error.message));
  }
}

async function cancelRun() {
  if (!state.busy) return;
  $("stop-button").disabled = true;
  executionLabel("正在取消…");
  // Signal the server as well as aborting this browser's stream.
  try {
    if (state.thread) await api(`/api/threads/${encodeURIComponent(state.thread)}/cancel?project_id=${encodeURIComponent(state.project)}`, { method: "POST" });
  } catch (error) { toast(`取消信号：${error.message}`); }
  finally {
    state.controller?.abort();
    $("stop-button").disabled = false;
  }
}

async function loadMemories() {
  $("memory-error").textContent = "";
  const project = state.project;
  try {
    const data = await api(`/api/memory/${encodeURIComponent(project)}`);
    if (project !== state.project) return;
    $("memory-list").replaceChildren();
    const memories = data.memories || [];
    if (!memories.length) $("memory-list").append(el("p", "small muted", "当前项目尚未保存记忆。"));
    for (const memory of memories) {
      const row = el("div", "memory-item");
      const content = el("div");
      content.append(el("strong", "", memory.key), el("p", "", memory.value));
      if (memory.updated_at) content.append(el("small", "", `更新于 ${formatTime(memory.updated_at)}`));
      const edit = el("button", "", "编辑");
      edit.type = "button";
      edit.addEventListener("click", () => {
        $("memory-key").value = memory.key;
        $("memory-value").value = memory.value;
        $("memory-value").focus();
      });
      const remove = el("button", "", "删除");
      remove.type = "button";
      remove.addEventListener("click", async () => {
        remove.disabled = true;
        try {
          await api(`/api/memory/${encodeURIComponent(project)}/${encodeURIComponent(memory.key)}`, { method: "DELETE" });
          await loadMemories();
          toast("已删除记忆");
        } catch (error) { $("memory-error").textContent = error.message; remove.disabled = false; }
      });
      row.append(content, edit, remove);
      $("memory-list").append(row);
    }
  } catch (error) { $("memory-error").textContent = error.message; }
}

function formatTime(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString("zh-CN", { hour12: false });
}

function updateVersions() {
  $("version-options").replaceChildren();
  const scopes = state.versions.filter((item) => !$("package").value || item.package === $("package").value);
  const versions = [...new Set(scopes.map((item) => item.version || (/^==[^,]+$/.test(item.version_scope || "") ? item.version_scope.slice(2) : "")).filter(Boolean))];
  for (const version of versions) {
    const option = el("option"); option.value = version; $("version-options").append(option);
  }
  $("version").title = scopes.length ? `现有资料范围：${[...new Set(scopes.map((item) => item.version_scope || "未声明"))].join("；")}` : "填写项目的实际版本；未知可留空";
}

async function initialize() {
  $("project-id").value = state.project;
  if (window.matchMedia("(max-width: 1000px)").matches) showEvidence(false);
  const results = await Promise.allSettled([api("/api/config"), api("/api/corpus"), loadThreads()]);
  if (results[0].status === "fulfilled") {
    const config = results[0].value;
    state.config = config;
    const offline = config.demo_mode === true || config.provider === "extractive" || config.model_provider === "extractive";
    $("provider-badge").textContent = offline ? "提取演示" : config.model || "模型已连接";
    $("provider-badge").classList.toggle("live", !offline);
    $("provider-badge").title = offline ? "无需模型 API，直接整理检索证据" : `${config.provider || config.model_provider || "API"} · ${config.model || ""}`;
    if (offline) {
      $("mode-notice").textContent = "当前为无需密钥的提取模式：执行真实检索并整理证据。它用于验证链路，不代表大模型回答效果。";
      $("mode-notice").hidden = false;
    } else if (config.embedding_provider === "tfidf") {
      $("mode-notice").textContent = "回答由模型生成；当前向量检索采用本地 TF-IDF 词项表示。配置 embedding API 后可使用语义向量。";
      $("mode-notice").hidden = false;
    }
    if (Array.isArray(config.project_roots) && config.project_roots.length) {
      $("allowed-roots").textContent = "可选目录包括 " + config.project_roots.join("、");
      $("project-options").replaceChildren(...config.project_roots.map(path => {
        const option = document.createElement("option");
        option.value = path;
        return option;
      }));
    }
  } else {
    $("provider-badge").textContent = "连接失败";
    notice(`无法读取服务配置：${results[0].reason.message}`);
  }
  if (results[1].status === "fulfilled") {
    const corpus = results[1].value;
    state.versions = corpus.versions || [];
    const stats = corpus.stats || {};
    const count = stats.chunks ?? stats.chunk_count ?? stats.total_chunks ?? 0;
    $("corpus-summary").textContent = `${count.toLocaleString()} 个资料片段 · ${state.versions.length} 个资料快照`;
    $("health-dot").classList.toggle("ready", count > 0);
    $("health-dot").classList.toggle("error", count === 0);
    const packages = [...new Set(state.versions.map((item) => item.package))].filter(Boolean);
    if (packages.length) {
      $("package").replaceChildren();
      const inherit = el("option", "", "沿用会话"); inherit.value = ""; $("package").append(inherit);
      for (const name of packages) { const option = el("option", "", name); option.value = name; $("package").append(option); }
    }
    updateVersions();
  } else {
    $("corpus-summary").textContent = "知识库读取失败";
    $("health-dot").classList.add("error");
    notice(`无法读取知识库：${results[1].reason.message}`);
  }
  if (results[2].status === "rejected") notice(`无法读取会话：${results[2].reason.message}`);
}

$("chat-form").addEventListener("submit", (event) => { event.preventDefault(); submitChat($("message").value); });
$("message").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
    event.preventDefault();
    submitChat($("message").value);
  }
});
$("message").addEventListener("input", () => { $("message").style.height = "auto"; $("message").style.height = `${Math.min($("message").scrollHeight, 180)}px`; });
$("stop-button").addEventListener("click", cancelRun);
$("new-thread").addEventListener("click", newThread);
$("refresh-threads").addEventListener("click", () => loadThreads().catch((error) => notice(error.message)));
$("package").addEventListener("change", updateVersions);
$("project-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (state.busy) return;
  const project = $("project-id").value.trim();
  if (!/^[\p{L}\p{N}_.-]{1,80}$/u.test(project)) { toast("项目 ID 只能包含文字、数字、下划线、点或短横线"); return; }
  state.project = project;
  localStorage.setItem("relyassist.project", project);
  newThread();
  try { await loadThreads(); } catch (error) { notice(error.message); }
});
$("evidence-toggle").addEventListener("click", () => showEvidence(document.querySelector(".shell").classList.contains("evidence-hidden")));
$("evidence-close").addEventListener("click", () => showEvidence(false));
$("menu-button").addEventListener("click", () => setMenu(!document.querySelector(".shell").classList.contains("menu-open")));
$("sidebar-backdrop").addEventListener("click", () => setMenu(false));
$("memory-button").addEventListener("click", () => { $("memory-title").textContent = `${state.project} · 项目记忆`; $("memory-dialog").showModal(); loadMemories(); });
$("memory-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = event.submitter;
  button.disabled = true;
  $("memory-error").textContent = "";
  try {
    await api(`/api/memory/${encodeURIComponent(state.project)}`, {
      method: "PUT", body: JSON.stringify({ key: $("memory-key").value.trim(), value: $("memory-value").value.trim() }),
    });
    $("memory-form").reset();
    await loadMemories();
    toast("已保存到当前项目");
  } catch (error) { $("memory-error").textContent = error.message; }
  finally { button.disabled = false; }
});
$("environment-button").addEventListener("click", () => { $("project-path").value = state.projectPath; $("environment-dialog").showModal(); });
$("environment-form").addEventListener("submit", (event) => {
  event.preventDefault();
  setProjectPath($("project-path").value.trim());
  $("environment-dialog").close();
  toast(state.projectPath ? "已设置项目路径，下次提问将使用只读工具" : "已清除项目路径");
});
$("clear-path").addEventListener("click", () => { setProjectPath(""); $("environment-dialog").close(); });
document.querySelectorAll("[data-close]").forEach((button) => button.addEventListener("click", () => $(button.dataset.close).close()));
document.querySelectorAll("[data-prompt]").forEach((button) => button.addEventListener("click", () => { $("message").value = button.dataset.prompt; $("message").focus(); }));
document.addEventListener("keydown", (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") { event.preventDefault(); newThread(); }
  if (event.key === "Escape") { setMenu(false); if (window.innerWidth <= 1000) showEvidence(false); }
});
initialize();
