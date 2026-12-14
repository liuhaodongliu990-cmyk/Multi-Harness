"use strict";
const $ = selector => document.querySelector(selector);
const params = new URLSearchParams(location.search);
const names = {
  assigned: "待领取", claimed: "已领取", in_progress: "执行中", changes_requested: "需返工",
  submitted: "待验收", accepted: "已验收"
};
const actions = {
  create: "派发任务", claim: "领取任务", begin: "开始执行", submit: "交付成果",
  rework: "要求返工", accept: "验收通过", comment: "留言"
};
const historyLabels = {
  create: "派发了任务", claim: "领取了任务", begin: "开始执行", submit: "提交了成果",
  rework: "提出返工意见", accept: "验收通过", comment: "留言"
};
const presence = {idle: "空闲", busy: "忙碌", offline: "离线"};
const pages = {tasks: "任务看板", chat: "会话消息", deliveries: "交付成果"};
const paths = {
  plus: "M12 5v14M5 12h14",
  chevron: "m6 9 6 6 6-6",
  folder: "M3 6a2 2 0 0 1 2-2h5l3 3h6a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z",
  board: "M4 3h16a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1ZM9 3v18M15 3v18M3 9h6M9 15h6M15 11h6",
  chat: "M4 4h16a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1H9l-6 4V5a1 1 0 0 1 1-1ZM7 9h10M7 13h6",
  box: "M3 8h18v12H3ZM2 4h20v4H2ZM9 12h6",
  search: "M19 11a8 8 0 1 1-16 0 8 8 0 0 1 16 0ZM17 17l5 5",
  menu: "M3 6h18M3 12h18M3 18h18",
  x: "M6 6l12 12M18 6 6 18",
  arrow: "M4 12h16m-6-6 6 6-6 6",
  file: "M5 3h9l5 5v13H5ZM14 3v6h5M8 13h8M8 17h5",
  clip: "M21 11 12 20a6 6 0 1 1-8.5-8.5l9-9a4 4 0 0 1 5.7 5.7l-9 9a2 2 0 0 1-2.8-2.8l8-8",
  download: "M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5"
};
const icon = key => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[key]}"/></svg>`;
document.querySelectorAll("[data-icon]").forEach(el => { el.innerHTML = icon(el.dataset.icon); });
const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({
  "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"
})[c]);
const blank = (text, type = "board") => `<div class="empty">${icon(type)}<p>${esc(text)}</p></div>`;
const option = (value, label) => `<option value="${esc(value)}">${esc(label)}</option>`;
const pill = status => `<span class="pill ${esc(status)}">${esc(names[status])}</span>`;
const when = value => new Date(value).toLocaleString("zh-CN", {
  month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false
});
function avatar(name) {
  const color = ["", "mint", "purple", "gold"][(name.codePointAt(0) || 0) % 4];
  return `<span class="avatar ${color}" aria-hidden="true">${esc(Array.from(name)[0]?.toUpperCase())}</span>`;
}

const state = {
  projects: [], project: params.get("project"), actor: params.get("as"), page: "tasks",
  filter: "", query: "", selected: null, tasks: [], detail: null, messages: [], socket: null, joined: false
};
const activeProject = () => state.projects.find(p => p.name === state.project);
const master = () => activeProject()?.master === state.actor;
const sessionPath = (action, actor = state.actor, project = state.project) =>
  "/sessions/" + encodeURIComponent(project) + "/" + action + "?as=" + encodeURIComponent(actor);

let toastTimer;
function notify(text) {
  const toast = $("#toast");
  toast.textContent = text;
  toast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { toast.hidden = true; }, 3200);
}

async function api(path, data, files = []) {
  const init = {cache: "no-store"};
  if (data) {
    init.method = "POST";
    if (files.length) {
      init.headers = {"X-Multi-Harness": "console"};
      init.body = new FormData();
      init.body.append("payload", JSON.stringify(data));
      for (const file of files) init.body.append("file", file);
    } else {
      init.headers = {"Content-Type": "application/json"};
      init.body = JSON.stringify(data);
    }
  }
  const reply = await fetch(path, init);
  const result = await reply.json();
  if (!reply.ok) throw new Error(result.error || `请求失败 (${reply.status})`);
  return result;
}

function key() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, "0")).join("");
}

function updateSelector(el, options, value) {
  if (el.innerHTML !== options) el.innerHTML = options;
  el.value = value;
}
function switchContext(project, actor) {
  leave();
  state.project = project;
  state.actor = actor;
  state.selected = null;
  state.messages = [];
  state.detail = null;
  state.tasks = [];
  state.query = "";
  state.filter = "";
  $("#query").value = "";
  $("#compose").reset();
  $("#chat-names").textContent = "";
  $("#chat-log").replaceChildren();
  $("#detail").replaceChildren();
  $("#tasks").replaceChildren();
  $("#recipient").replaceChildren();
  refresh();
}
function leave() {
  state.joined = false;
  const socket = state.socket;
  state.socket = null;
  socket?.close();
}
function connect() {
  leave();
  const socket = new WebSocket("ws://" + location.host + sessionPath("ws"));
  state.socket = socket;
  socket.onmessage = event => {
    if (socket !== state.socket) return;
    if (JSON.parse(event.data).type === "ready") {
      state.joined = true;
      notify("已加入 " + state.project + " · " + state.actor);
      refresh();
    }
  };
  socket.onclose = () => {
    if (state.socket !== socket) return;
    state.joined = false;
    refresh();
    setTimeout(() => { if (state.socket === socket) connect(); }, 2500);
  };
}

function renderShell() {
  const p = activeProject();
  $("#setup").hidden = Boolean(p);
  $("#identity").hidden = !p;
  $("#workspace").hidden = !p;
  $("#project-name").textContent = p?.name || "协作控制台";
  $("#page-title").textContent = pages[state.page];
  $("#project").disabled = !p;
  updateSelector($("#project"), state.projects.map(v => option(v.name, v.name)).join(""), state.project);
  $("#members").innerHTML = (p?.members || []).map(m => `
    <li>${avatar(m.name)}<div><b title="${esc(m.name)}">${esc(m.name)}</b>
    <small>${m.role === "master" ? "负责人" : "助手"}${m.active_count ? " · " + m.active_count + " 项在手" : ""}</small></div>
    <span class="presence"><i class="dot ${m.presence}"></i>${presence[m.presence]}</span></li>`).join("");
  $("#member-count").textContent = p?.members.length || 0;
  if (!p) return;
  const actorOptions = p.members.map(m => option(m.name, m.name + (m.role === "master" ? " · 负责人" : " · 助手"))).join("");
  updateSelector($("#actor"), actorOptions, state.actor);
  $("#my-avatar").innerHTML = avatar(state.actor);
  $("#join").textContent = state.joined ? "退出会话" : state.socket ? "重新连接中" : "加入会话";
  $("#join").dataset.act = state.socket ? "leave" : "join";
  $("#dispatch").hidden = !master() || state.page !== "tasks";
  $("#board").hidden = state.page === "chat";
  $("#conversation").hidden = state.page !== "chat";
  document.querySelectorAll("[data-nav]").forEach(button => {
    button.classList.toggle("active", button.dataset.nav === state.page);
    button.setAttribute("aria-current", button.dataset.nav === state.page ? "page" : "false");
  });
  const target = $("#recipient");
  const available = p.members.filter(m => m.name !== state.actor);
  const selected = Array.from(target.options).length ? target.value : (master() ? "" : p.master);
  updateSelector(target, option("", "全体成员") + available.map(m => option(m.name, m.name)).join(""), selected);
  if (target.selectedIndex < 0) target.value = "";
}

function renderList() {
  const artifacts = state.page === "deliveries";
  const rows = state.tasks.filter(t => !artifacts || t.submission_id);
  const filters = artifacts ? ["","submitted","changes_requested","accepted"] : ["",...Object.keys(names)];
  $("#filters").innerHTML = filters.map(k => {
    const count = k ? rows.filter(t => t.state === k).length : rows.length;
    return `<button data-filter="${k}" class="${k === state.filter ? "active" : ""}" aria-pressed="${k === state.filter}">${names[k] || "全部"}<span>${count}</span></button>`;
  }).join("");
  const visible = rows.filter(t => (!state.filter || t.state === state.filter) &&
    (`#${t.id} ${t.title} ${t.assignee}`.toLowerCase().includes(state.query.toLowerCase().trim())));
  if (!visible.some(t => t.id === state.selected)) state.selected = visible[0]?.id ?? null;
  $("#tasks").innerHTML = visible.map(t => `
    <button class="task ${state.selected === t.id ? "selected" : ""}" data-id="${t.id}"
        aria-pressed="${state.selected === t.id}">
      <span class="row between"><span class="task-id">#${t.id}</span>${pill(t.state)}</span>
      <strong>${esc(t.title)}</strong>
      <span class="row between"><span class="row"><span>${avatar(t.assignee)}</span>
      <span class="member">${esc(t.assignee)}</span></span><small>${when(t.updated_at)}</small></span>
    </button>`).join("") || blank(state.query || state.filter ? "没有匹配的任务" : artifacts ? "暂无交付成果" : "暂无任务");
}

function filesOf(m) {
  return m.attachments.map((f, i) => {
    const href = sessionPath("attachment") + "&message=" + m.id + "&index=" + i;
    const viewable = f.kind === "text" || /\.(md|txt|json|log|csv)$/i.test(f.name) ||
      /^(image\/jpeg|image\/png|image\/webp|image\/gif)$/.test(f.mime);
    const size = f.size < 1024 ? f.size + " B" : f.size < 1048576 ? (f.size / 1024).toFixed(1) + " KB" :
      (f.size / 1048576).toFixed(1) + " MB";
    return `<div class="attachment">${icon("file")}
      ${viewable ? `<button class="file-name" data-act="preview" data-file="${esc(href)}" data-mime="${esc(f.mime)}">${esc(f.name)}</button>` :
        `<a class="file-name" href="${esc(href)}" download>${esc(f.name)}</a>`}
      <span class="sub">${size}</span><a href="${esc(href)}" download title="下载附件" aria-label="下载 ${esc(f.name)}">${icon("download")}</a></div>`;
  }).join("");
}
function renderEvent(m, chat = false) {
  const action = m.task?.action;
  let content = m.text;
  if (!chat && action === "create" && content.startsWith(m.task.title)) content = content.slice(m.task.title.length).trim();
  if (!chat && action && action !== "create" && action !== "comment") {
    content = content.replace(/^(?:(?:已领取任务|开始执行任务|请求返工|已验收任务) #\d+|任务 #\d+ 已交付)。?/, "");
  }
  const related = chat && m.task ? `<button class="link" data-open="${m.task.id}">#${m.task.id} ${esc(m.task.title)}</button>` : "";
  return `<article class="event">${avatar(m.sender)}
    <div class="body"><div class="line"><b>${esc(m.sender)}</b>
      <span class="sub">${chat ? (m.to ? "→ " + esc(m.to) : "向全体成员") : historyLabels[action]}</span>
      <time title="${esc(m.created_at)}">${when(m.created_at)}</time></div>
      ${related}<p>${esc(content)}</p>${filesOf(m)}
      <div class="sub">消息 #${m.id}${!chat && m.to ? (m.recipient_acknowledged ? " · " + esc(m.to) + " 已确认处理" : " · 已投递") : ""}</div>
    </div></article>`;
}
function renderDetail() {
  const t = state.detail;
  const area = $("#detail");
  if (!t || t.id !== state.selected) {
    area.innerHTML = blank(state.selected ? "正在读取任务…" : "选择任务查看详情");
    return;
  }
  const artifacts = state.page === "deliveries";
  const ops = [];
  if (master() && t.state === "submitted") ops.push("accept", "rework");
  if (state.actor === t.assignee) {
    if (["assigned","changes_requested"].includes(t.state)) ops.push("claim");
    if (t.state === "claimed") ops.push("begin");
    if (["claimed","in_progress"].includes(t.state)) ops.push("submit");
  }
  if (master() || t.assignee === state.actor) ops.push("comment");
  const needsReviewer = master() && state.actor === t.assignee;
  const events = artifacts ? t.events.filter(m => m.task.action === "submit").reverse() : t.events;
  area.innerHTML = `<div class="detail-title">
    <div class="row"><span class="task-id">任务 #${t.id}</span>${pill(t.state)}</div>
    <h2>${esc(t.title)}</h2>
    <div class="meta">${avatar(t.creator)}<strong>${esc(t.creator)}</strong>${icon("arrow")}
      ${avatar(t.assignee)}<strong>${esc(t.assignee)}</strong>${t.reworks ? `<span>· 已返工 ${t.reworks} 次</span>` : ""}</div>
    <div class="actions">
      ${needsReviewer ? '<span class="sub">接单成员和验收人相同，请先在 CLI 交接负责人。</span>' :
        ops.map((op,i) => `<button class="${i === 0 && op !== "comment" ? "primary" : "secondary"}" data-op="${op}">${actions[op]}</button>`).join("")}
      ${artifacts ? `<button class="link" data-open="${t.id}">查看完整任务</button>` : ""}
    </div></div>
    <div class="timeline"><h3>${artifacts ? "历次交付" : "任务动态"}</h3>
    ${events.map(m => renderEvent(m)).join("")}</div>`;
}
function renderChat() {
  const log = $("#chat-log");
  const pinned = log.scrollHeight - log.scrollTop - log.clientHeight < 48;
  $("#compose").hidden = !state.joined;
  if (!state.joined) {
    log.innerHTML = blank("加入会话后可收发消息", "chat");
    return;
  }
  log.innerHTML = state.messages.map(m => renderEvent(m, true)).join("") || blank("暂无会话消息", "chat");
  if (pinned) log.scrollTop = log.scrollHeight;
}

let revision = 0;
let refreshing = false;
async function refresh() {
  revision++;
  if (refreshing) return;
  refreshing = true;
  try {
    for (;;) {
      const run = revision;
      const data = await api("/api/projects");
      if (run !== revision) continue;
      state.projects = data.projects;
      const p = activeProject() || data.projects[0];
      if (p) {
        state.project = p.name;
        if (!p.members.some(m => m.name === state.actor)) state.actor = p.master;
        const nextUrl = new URL(location.href);
        nextUrl.search = new URLSearchParams({project: p.name, as: state.actor}).toString();
        if (nextUrl.href !== location.href) history.replaceState(null, "", nextUrl);
      }
      renderShell();
      if (p && state.page === "chat") {
        if (state.joined) {
          let after = state.messages.at(-1)?.id || 0;
          for (;;) {
            const page = await api(sessionPath("messages") + "&after=" + after);
            if (run !== revision) break;
            state.messages.push(...page.messages);
            after = page.next_after;
            if (page.messages.length < 100) break;
          }
          if (run !== revision) continue;
        }
        renderChat();
      } else if (p) {
        const result = await api(sessionPath("tasks"));
        if (run !== revision) continue;
        state.tasks = result.tasks;
        renderList();
        const detail = state.selected ? await api(sessionPath("tasks") + "&id=" + state.selected) : null;
        if (run !== revision) continue;
        state.detail = detail;
        renderDetail();
      }
      $("#failure").hidden = true;
      if (run === revision) break;
    }
  } catch (error) {
    $("#failure").hidden = false;
    $("#failure").textContent = "读取项目失败 · " + error.message;
  } finally { refreshing = false; }
}

function navigate(page, taskId = null) {
  state.page = page;
  state.filter = "";
  state.query = "";
  state.selected = taskId;
  $("#query").value = "";
  menu(false);
  renderShell();
  refresh();
}
function menu(open) {
  $("#side").classList.toggle("open", open);
  $("#scrim").hidden = !open;
}
function pickTask(id) {
  state.selected = id;
  renderList();
  renderDetail();
  refresh();
  if (matchMedia("(max-width: 700px)").matches) $("#detail").scrollIntoView({behavior: "smooth", block: "start"});
}

const dialog = $("#dialog");
const dialogForm = $("#dialog-form");
function form(title, fields, submit, onSubmit) {
  dialog.classList.remove("preview");
  $("#dialog-title").textContent = title;
  $("#dialog-body").innerHTML = fields;
  $("#dialog-error").hidden = true;
  $("#confirm").textContent = submit;
  $("#confirm").disabled = false;
  const operationKey = key();
  dialogForm.onsubmit = async event => {
    event.preventDefault();
    if ($("#confirm").disabled) return;
    $("#confirm").disabled = true;
    try {
      await onSubmit(new FormData(dialogForm), operationKey);
      dialog.close();
      await refresh();
    } catch (error) {
      $("#dialog-error").hidden = false;
      $("#dialog-error").textContent = error.message;
    } finally { $("#confirm").disabled = false; }
  };
  dialog.showModal();
}
const fileField = '<label>附件<input name="files" type="file" multiple></label>';
const filesFrom = fields => fields.getAll("files").filter(f => f.name);
function newProject() {
  form("新建项目", `<label>项目名称<input name="project" maxlength="128" required autofocus></label>
    <label>负责人成员名<input name="leader" maxlength="64" required placeholder="例如 gemini"></label>`,
    "创建并加入", async fields => {
      const project = fields.get("project").trim();
      const actor = fields.get("leader").trim();
      await api(sessionPath("create", actor, project), {});
      switchContext(project, actor);
      state.page = "tasks";
      connect();
    });
}
function join() {
  const p = activeProject();
  const members = p.members.map(m => option(m.name, m.name + (m.role === "master" ? " · 负责人" : " · 助手"))).join("");
  form("加入会话", `<label>成员身份<select name="member">${members}<option value="">＋ 添加新助手</option></select></label>
    <label id="new-member" hidden>新助手名称<input maxlength="64" name="name" placeholder="例如 codex-2"></label>
    <p class="sub">加入后可以用该成员的身份处理任务、收发消息。</p>`, "确认加入", async fields => {
      const actor = fields.get("member") || fields.get("name").trim();
      await api(sessionPath("join", actor), {});
      if (actor !== state.actor) switchContext(p.name, actor);
      connect();
    });
  const picker = dialogForm.elements.member;
  picker.value = state.actor;
  picker.onchange = () => {
    $("#new-member").hidden = Boolean(picker.value);
    $("#new-member input").required = !picker.value;
  };
}
function taskForm(op) {
  const p = activeProject();
  const t = state.detail;
  const dispatch = op === "create";
  const recipient = dispatch ? "" : master() ? t.assignee : p.master;
  const helperOptions = p.members.filter(m => m.role === "helper")
    .map(m => option(m.name, m.name + " · " + presence[m.presence])).join("");
  const intro = dispatch ? `<label>任务标题<input name="title" required maxlength="160" autofocus></label>
    <label>交给<select name="assignee"><option value="">自动选择在线空闲助手</option>${helperOptions}</select></label>` :
    `<p class="sub">任务 #${t.id} · ${esc(t.title)}<br>发给 ${esc(recipient)}</p>`;
  const bodyLabel = {create:"任务范围及验收条件",submit:"交付说明",rework:"返工意见",comment:"留言"}[op] || "补充说明（可选）";
  const length = ["claim","begin","accept"].includes(op) ? 2 : 4;
  const notice = state.joined ? "" : `<p class="sub">将以 ${esc(state.actor)} 的身份加入会话并提交。</p>`;
  const scope = sessionPath("tasks");
  form(actions[op], intro + `<label>${bodyLabel}<textarea rows="${length}" name="text"></textarea></label>` +
    fileField + notice, actions[op], async (fields, operationKey) => {
      if (scope !== sessionPath("tasks")) throw new Error("当前身份已变化，请重新打开操作。");
      const data = {key:operationKey, text:fields.get("text").trim(), task:{action:op}};
      if (dispatch) {
        data.task.title = fields.get("title").trim();
        data.to = fields.get("assignee") || null;
        data.task.auto = !data.to;
      } else {
        data.task.id = t.id;
        data.task.expected = t.latest_id;
      }
      const receipt = await api(scope, data, filesFrom(fields));
      if (!state.socket) connect();
      state.selected = receipt.task.id;
      state.query = "";
      $("#query").value = "";
      state.filter = "";
      notify(`${actions[op]}成功 · 任务 #${receipt.task.id} · 消息 #${receipt.id}`);
    });
}
async function preview(button) {
  const path = button.dataset.file;
  dialog.classList.add("preview");
  $("#dialog-title").textContent = button.textContent;
  $("#dialog-body").innerHTML = '<p>正在读取附件…</p>';
  $("#dialog-error").hidden = true;
  dialogForm.onsubmit = event => event.preventDefault();
  dialog.showModal();
  const abort = new AbortController();
  dialog.addEventListener("close", () => abort.abort(), {once:true});
  try {
    const response = await fetch(path, {signal:abort.signal});
    if (!response.ok) throw new Error("附件已不可用");
    if (Number(response.headers.get("Content-Length")) > 8 * 1024 * 1024) {
      abort.abort();
      $("#dialog-body").textContent = "附件超过 8 MB，请下载后查看。";
      return;
    }
    const blob = await response.blob();
    if (abort.signal.aborted) return;
    if (button.dataset.mime.startsWith("image/")) {
      const img = new Image();
      img.src = URL.createObjectURL(new Blob([blob], {type:button.dataset.mime}));
      img.alt = button.textContent;
      dialog.addEventListener("close", () => URL.revokeObjectURL(img.src), {once:true});
      $("#dialog-body").replaceChildren(img);
    } else {
      const pre = document.createElement("pre");
      pre.textContent = await blob.text();
      if (!abort.signal.aborted) $("#dialog-body").replaceChildren(pre);
    }
  } catch (error) {
    if (!abort.signal.aborted) $("#dialog-body").textContent = error.message;
  }
}
$("#project").onchange = event => {
  switchContext(event.target.value, null);
  menu(false);
};
$("#actor").onchange = event => switchContext(state.project, event.target.value);
$("#query").oninput = event => {
  state.query = event.target.value;
  renderList();
  renderDetail();
  refresh();
};
$("#scrim").onclick = () => menu(false);
document.addEventListener("keydown", event => {
  if (event.key === "Escape") menu(false);
});
document.addEventListener("click", event => {
  const button = event.target.closest("button");
  if (!button || button.disabled) return;
  const d = button.dataset;
  if (d.nav) return navigate(d.nav);
  if (d.open) return navigate("tasks", Number(d.open));
  if (d.id) return pickTask(Number(d.id));
  if (d.op) return taskForm(d.op);
  if (d.filter !== undefined) {
    state.filter = d.filter;
    renderList();
    renderDetail();
    return refresh();
  }
  switch(d.act) {
    case "close": dialog.close(); break;
    case "menu": menu(true); break;
    case "new-project": newProject(); break;
    case "join": join(); break;
    case "leave": leave(); refresh(); notify("已退出网页会话"); break;
    case "dispatch": taskForm("create"); break;
    case "preview": preview(button); break;
  }
});
$("#chat-files").onchange = event => {
  $("#chat-names").textContent = Array.from(event.target.files, f => f.name).join("、");
};
$("#chat-text").onkeydown = event => {
  if (event.ctrlKey && event.key === "Enter") $("#compose").requestSubmit();
};
$("#compose").onsubmit = async event => {
  event.preventDefault();
  const send = $("#compose button");
  const text = $("#chat-text").value.trim();
  const files = $("#chat-files").files;
  if (send.disabled || !state.joined || (!text && !files.length)) return;
  send.disabled = true;
  try {
    const path = sessionPath("messages");
    const data = {key:key(), text, to:$("#recipient").value || null};
    await api(path, data, files);
    if (sessionPath("messages") === path) {
      $("#chat-text").value = "";
      $("#chat-files").value = "";
      $("#chat-names").textContent = "";
      $("#chat-log").scrollTop = $("#chat-log").scrollHeight;
    }
    refresh();
  } catch (error) { notify(error.message); }
  finally { send.disabled = false; }
};
$("#host").textContent = location.host;
const live = new EventSource("/api/updates");
live.onmessage = () => {
  $("#network-dot").className = "dot idle";
  $("#network").textContent = "实时同步";
  refresh();
};
live.onerror = () => {
  $("#network-dot").className = "dot busy";
  $("#network").textContent = "重新连接中";
};
refresh();
