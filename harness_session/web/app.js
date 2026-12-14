"use strict";
const $ = selector => document.querySelector(selector);
const params = new URLSearchParams(location.search);
function pref(key, fallback) {
  try { return localStorage.getItem("mh." + key) ?? fallback; }
  catch { return fallback; }
}
function save(key, value) {
  try { localStorage.setItem("mh." + key, value); } catch { /* Preferences are optional. */ }
}
let english = (params.get("lang") || pref("lang", "zh")) === "en";
const tr = (zh, en) => english ? en : zh;
const reduced = matchMedia("(prefers-reduced-motion: reduce)");
const state = {
  projects: [], project: params.get("project"), actor: params.get("as"), page: "tasks",
  view: pref("view", "board"), filter: "", member: "", query: "", selected: null,
  tasks: [], detail: null, messages: [], socket: null, joined: false, live: false,
  night: pref("night", "0") === "1", paused: pref("paused", "0") === "1",
  collapsed: pref("collapsed", "0") === "1", crewPage: 0
};
let names, actions, historyLabels, presence, pages;
function localize() {
  names = {assigned:tr("待领取","Assigned"), claimed:tr("已领取","Claimed"), in_progress:tr("执行中","In progress"),
    changes_requested:tr("需返工","Changes requested"), submitted:tr("待验收","In review"), accepted:tr("已验收","Accepted")};
  actions = {create:tr("派发任务","New task"),claim:tr("领取任务","Claim"),begin:tr("开始执行","Start work"),
    submit:tr("交付成果","Submit work"),rework:tr("要求返工","Request changes"),accept:tr("验收通过","Accept"),comment:tr("留言","Comment")};
  historyLabels = {create:tr("派发了任务","Assigned"),claim:tr("领取了任务","Claimed"),begin:tr("开始执行","Started work"),
    submit:tr("提交了成果","Submitted work"),rework:tr("提出返工意见","Requested changes"),
    accept:tr("验收通过","Accepted"),comment:tr("留言","Commented")};
  presence = {idle:tr("空闲","Idle"),busy:tr("忙碌","Busy"),offline:tr("离线","Offline")};
  pages = {tasks:tr("任务看板","Task board"),chat:tr("会话消息","Messages"),deliveries:tr("交付成果","Deliveries")};
  document.documentElement.lang = tr("zh-CN","en");
  document.title = tr("Multi-Harness · 协作控制台","Multi-Harness · Workspace");
  document.querySelectorAll("[data-en]").forEach(el => {
    el.dataset.zh ??= el.textContent;
    el.textContent = tr(el.dataset.zh, el.dataset.en);
  });
  document.querySelectorAll("[data-label]").forEach(el => {
    el.dataset.zh ??= el.getAttribute("aria-label");
    el.title = tr(el.dataset.zh, el.dataset.label);
    el.setAttribute("aria-label", el.title);
  });
  $("#language").title = tr("English","简体中文");
  $("#language").setAttribute("aria-label", $("#language").title);
  $("#query").placeholder = tr("搜索任务或成员","Search tasks");
  $("#chat-text").placeholder = tr("写消息，Ctrl + Enter 发送","Write a message. Ctrl + Enter to send");
  renderNetwork();
}
const paths = {
  plus: "M12 5v14M5 12h14",
  chevron: "m6 9 6 6 6-6",
  folder: "M3 6a2 2 0 0 1 2-2h5l3 3h6a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z",
  board: "M4 3h16a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1ZM9 3v18M15 3v18M3 9h6M9 15h6M15 11h6",
  chat: "M4 4h16a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1H9l-6 4V5a1 1 0 0 1 1-1ZM7 9h10M7 13h6",
  box: "M3 8h18v12H3ZM2 4h20v4H2ZM9 12h6",
  search: "M19 11a8 8 0 1 1-16 0 8 8 0 0 1 16 0ZM17 17l5 5",
  x: "M6 6l12 12M18 6 6 18",
  arrow: "M4 12h16m-6-6 6 6-6 6",
  file: "M5 3h9l5 5v13H5ZM14 3v6h5M8 13h8M8 17h5",
  clip: "M21 11 12 20a6 6 0 1 1-8.5-8.5l9-9a4 4 0 0 1 5.7 5.7l-9 9a2 2 0 0 1-2.8-2.8l8-8",
  columns: "M4 4h16v16H4zM9 4v16m6-16v16",
  list: "M3 6h2m4 0h12M3 12h2m4 0h12M3 18h2m4 0h12",
  filter: "M3 6h4m4 0h10m-18 6h10m4 0h4M3 18h4m4 0h10M7 4h4v4H7zM13 10h4v4h-4zM7 16h4v4H7z",
  moon: "M20.8 14.1A9 9 0 0 1 9.9 3.2 9 9 0 1 0 20.8 14.1Z",
  sun: "M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0ZM12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5",
  play: "M6 4l14 8-14 8z", pause: "M7 5h3v14H7zM14 5h3v14h-3z", up: "m6 15 6-6 6 6",
  language: "M2 6h12M8 3v3m4 0c-1 6-5 10-9 12m2-9c1 3 4 6 7 7m0 5 5-12 5 12m-8-4h6",
  send: "M3 3l18 9-18 9 3-9zM6 12h15",
  crown: "m2 6 5 4 5-7 5 7 5-4-3 12H5ZM6 21h12",
  activity: "M3 12h4l3-8 4 16 3-8h4",
  review: "m12 2 9 10-9 10-9-10zM12 8v5m0 3v.1",
  check: "m5 12 4 4L19 6",
  exit: "M10 4H4v16h6m-1-8h12m-5-5 5 5-5 5",
  enter: "M13 4h6v16h-6M2 12h13m-5-5 5 5-5 5",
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
const when = value => new Date(value).toLocaleString(tr("zh-CN","en-GB"), {
  month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false
});

const portraits = new Map();
function skinOf(name) {
  if (!portraits.has(name)) portraits.set(name, portraits.size % 6);
  return portraits.get(name);
}
function avatar(name) {
  const id = skinOf(name);
  return `<span class="avatar skin-${id}" aria-hidden="true"><canvas width="26" height="26" data-face="${id}"></canvas></span>`;
}
const drawer = $("#task-drawer");
const dialog = $("#dialog");
const dialogForm = $("#dialog-form");
const activeProject = () => state.projects.find(p => p.name === state.project);
const master = () => activeProject()?.master === state.actor;
const sessionPath = (action, actor = state.actor, project = state.project) =>
  "/sessions/" + encodeURIComponent(project) + "/" + action + "?as=" + encodeURIComponent(actor);

let toastTimer;
function notify(text) {
  const toast = $("#toast");
  (drawer.open ? drawer : document.body).append(toast);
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
  if (!reply.ok) throw new Error(result.error || `${tr("请求失败","Request failed")} (${reply.status})`);
  return result;
}

function key() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, "0")).join("");
}

function updateSelector(el, options, value) {
  if (el.innerHTML !== options) el.innerHTML = options;
  el.value = value;
}

function clearFilters() {
  state.query = state.filter = state.member = "";
  $("#query").value = "";
}
function closeDetail() {
  if (drawer.open) document.body.append($("#toast"));
  drawer.close();
  state.detail = state.selected = null;
  $("#detail").replaceChildren();
  $("#detail").cachedHTML = "";
}
function switchContext(project, actor) {
  leave();
  if (project !== state.project) portraits.clear();
  state.project = project;
  state.actor = actor;
  closeDetail();
  state.crewPage = 0;
  state.messages = [];
  state.tasks = [];
  clearFilters();
  $("#compose").reset();
  $("#chat-names").textContent = "";
  $("#chat-log").replaceChildren();
  $("#tasks").replaceChildren();
  $("#tasks").cachedHTML = "";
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
      notify(tr("已加入 ","Joined ") + state.project + " · " + state.actor);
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



function renderNetwork() {
  $("#network-dot").className = "dot " + (state.live ? "idle" : "busy");
  $("#network").textContent = state.live ? tr("实时同步","Live") : tr("正在连接","Connecting");
  $("#host").textContent = location.host;
}
function sceneButton(id, glyph, label) {
  const button = $("#" + id);
  button.innerHTML = icon(glyph);
  button.title = label;
  button.setAttribute("aria-label", label);
}
function sceneSettings() {
  $("#studio").classList.toggle("collapsed", state.collapsed);
  $("#studio").classList.toggle("evening", state.night);
  sceneButton("night", state.night ? "sun" : "moon", state.night ? tr("切换到白天","Day scene") : tr("切换到夜晚","Night scene"));
  sceneButton("collapse", state.collapsed ? "chevron" : "up", state.collapsed ? tr("展开场景","Show scene") : tr("收起场景","Collapse scene"));
  const paused = state.paused || reduced.matches;
  sceneButton("motion", paused ? "play" : "pause", paused ? tr("播放动画","Play animation") : tr("暂停动画","Pause animation"));
  $("#motion").disabled = reduced.matches;
  if (reduced.matches) $("#motion").title = tr("系统已启用减少动效","Reduced motion is enabled");
  studio.night(state.night);
  studio.pause(paused || state.collapsed);
}
function renderCrew() {
  const p = activeProject();
  const people = p ? p.members : Array.from({length:4}, () => ({name:"",presence:"idle"}));
  const count = Math.min(7, Math.max(2, Math.floor($("#studio").clientWidth / 153)));
  const pageCount = Math.ceil(people.length / count);
  state.crewPage %= pageCount;
  const start = count * state.crewPage;
  const group = people.slice(start, start + count);
  const crew = $("#crew");
  const markup = group.map((m, i) => {
    const skin = p ? skinOf(m.name) : i;
    const figure = `<canvas width="40" height="44" data-skin="${skin}" data-presence="${m.presence}" aria-hidden="true"></canvas>`;
    if (!p) return `<span class="sprite">${figure}</span>`;
    const hint = `${m.name} · ${presence[m.presence]} · ${tr("查看相关任务","Filter by member")}`;
    const badge = m.role === "master" ? icon("crown") : "";
    return `<button class="sprite ${m.presence}" data-member="${esc(m.name)}" title="${esc(hint)}"
        aria-label="${esc(hint)}" aria-pressed="${state.member === m.name}">
      <span class="nameplate">${badge}<b>${esc(m.name)}</b><i class="dot ${m.presence}"></i></span>${figure}</button>`;
  }).join("");
  if (crew.cachedHTML !== markup) {
    crew.innerHTML = markup;
    crew.cachedHTML = markup;
    studio.draw();
  }
  $("#next-crew").hidden = !p || pageCount < 2;
  $("#roster").hidden = !p;
  if (p) $("#roster").innerHTML = `<i class="dot idle"></i>${people.filter(m=>m.online).length} / ${people.length} ${tr("在线","online")}${icon("chevron")}`;
}
new ResizeObserver(renderCrew).observe($("#studio"));
reduced.addEventListener("change", sceneSettings);

function teamList() {
  return `<h3>${tr("项目成员","Project members")} · ${activeProject().members.length}</h3>` + activeProject().members.map(m => `
    <button class="member" data-member="${esc(m.name)}" title="${tr("查看相关任务","View related tasks")}">
      ${avatar(m.name)}<span><b>${esc(m.name)}</b><small>${m.role === "master" ? tr("负责人","Lead") : tr("助手","Helper")}
        ${m.active_count ? " · " + m.active_count + tr(" 项在手"," active") : ""}</small></span>
      <span class="presence"><i class="dot ${m.presence}"></i>${presence[m.presence]}</span>
    </button>`).join("");
}
function showTeam() {
  dialog.className = "roster";
  $("#dialog-title").textContent = activeProject().name;
  $("#dialog-body").innerHTML = teamList() + `<button type="button" class="secondary" data-act="add-helper">${icon("plus")}${tr("添加助手","Add helper")}</button>`;
  $("#dialog-error").hidden = true;
  dialogForm.onsubmit = e => e.preventDefault();
  studio.paintFaces();
  dialog.showModal();
}
function renderShell() {
  const p = activeProject();
  $("#setup").hidden = Boolean(p);
  for (const el of [$("#projects"), $("#identity"), $("#workspace"), $("nav")]) el.hidden = !p;
  renderCrew();
  if (!p) return;
  updateSelector($("#project"), state.projects.map(v => option(v.name, v.name)).join(""), state.project);
  const opts = p.members.map(m => option(m.name, m.name + (m.role === "master" ? tr(" · 负责人"," · Lead") : tr(" · 助手"," · Helper"))));
  updateSelector($("#actor"), opts.join(""), state.actor);
  $("#my-avatar").innerHTML = avatar(state.actor);
  $("#my-name").textContent = state.actor;
  const join = $("#join");
  join.innerHTML = icon(state.socket ? "exit" : "enter") + `<span>${state.joined ? tr("退出会话","Leave") : state.socket ? tr("连接中","Connecting") : tr("加入会话","Join")}</span>`;
  join.dataset.act = state.socket ? "leave" : "join";
  $("#page-title").textContent = pages[state.page];
  const chat = state.page === "chat";
  $("#dispatch").hidden = !master() || state.page !== "tasks";
  $("#dispatch [data-en]").textContent = p.members.length === 1 ? tr("添加助手","Add helper") : actions.create;
  $("#controls").hidden = $("#board").hidden = $("#task-count").hidden = $("#applied").hidden = chat;
  $("#conversation").hidden = !chat;
  document.querySelectorAll("[data-nav]").forEach(button => {
    button.classList.toggle("active", button.dataset.nav === state.page);
    button.setAttribute("aria-current", button.dataset.nav === state.page ? "page" : "false");
  });
  if (chat) {
    $("#chat-team").innerHTML = teamList();
    const target = $("#recipient");
    const available = p.members.filter(m => m.name !== state.actor);
    const selected = target.options.length ? target.value : (master() ? "" : p.master);
    updateSelector(target, option("", tr("全体成员","Everyone")) + available.map(m => option(m.name, m.name)).join(""), selected);
    if (target.selectedIndex < 0) target.value = "";
  }
  studio.paintFaces();
}

const lanes = [
  ["assigned","changes_requested"], ["claimed","in_progress"], ["submitted"], ["accepted"]
];
function moveOptions(t) {
  const helper = t.assignee === state.actor;
  if (master() && helper) return {};
  if (helper && lanes[0].includes(t.state)) return {1:"claim"};
  if (helper && lanes[1].includes(t.state)) return {2:"submit"};
  if (master() && t.state === "submitted") return {0:"rework",3:"accept"};
  return {};
}
function renderCard(t, list) {
  const draggable = !list && !!Object.keys(moveOptions(t)).length;
  return `<button class="task" data-id="${t.id}" draggable="${draggable}" aria-haspopup="dialog">
    <span class="card-top"><span class="task-id">#${t.id}</span>${pill(t.state)}</span>
    <span class="card-copy"><strong>${esc(t.title)}</strong>${t.description && !list ? `<span>${esc(t.description)}</span>` : ""}</span>
    <span class="card-bottom">
      <span class="owner">${avatar(t.assignee)}<b>${esc(t.assignee)}</b></span>
      <span class="activity" title="${tr("任务动态","Task events")} · ${t.event_count}">${t.has_attachments ? icon("clip") : ""}${icon("activity")}${t.event_count}</span>
      <time title="${esc(t.updated_at)}">${when(t.updated_at)}</time>
    </span>
  </button>`;
}
function renderList() {
  const artifacts = state.page === "deliveries";
  const list = state.view === "list" || artifacts;
  $("#view-toggle").hidden = artifacts;
  document.querySelectorAll("[data-view]").forEach(b => b.setAttribute("aria-pressed", b.dataset.view === state.view));
  updateSelector($("#status-filter"), option("", tr("全部状态","All statuses")) +
    Object.entries(names).map(([k,v]) => option(k,v)).join(""), state.filter);
  updateSelector($("#member-filter"), option("", tr("全部成员","All members")) +
    activeProject().members.map(m => option(m.name,m.name)).join(""), state.member);
  const search = state.query.toLowerCase().trim();
  const rows = state.tasks.filter(t => (!artifacts || t.submission_id) && (!state.filter || t.state === state.filter) &&
    (!state.member || [t.creator,t.assignee].includes(state.member)) &&
    (`#${t.id} ${t.title} ${t.assignee} ${t.creator} ${t.description}`.toLowerCase().includes(search)));
  const chips = [names[state.filter], state.member].filter(Boolean);
  $("#filter-button").classList.toggle("filtered", chips.length > 0);
  $("#applied").innerHTML = chips.length ?
    `<button data-act="clear">${esc(chips.join(" / "))}${icon("x")}</button>` : "";
  $("#task-count").textContent = rows.length;
  const target = $("#tasks");
  const empty = tr("没有匹配的任务","No matching tasks");
  const titles = [tr("待处理","To do"),tr("进行中","In progress"),tr("待验收","In review"),tr("已验收","Accepted")];
  target.className = list ? "list" : "kanban";
  const html = list ? rows.map(t=>renderCard(t,true)).join("") || blank(artifacts && !search && !chips.length ?
      tr("还没有交付成果","No deliveries yet") : empty, artifacts ? "box" : "board") :
    lanes.map((statuses,i) => {
      const cards = rows.filter(t=>statuses.includes(t.state));
      const add = master() && !i && !search && !chips.length && activeProject().members.length > 1;
      const text = search || chips.length ? empty : [tr("暂无待处理任务","Nothing queued"),tr("等待领取任务","Waiting for a claim"),
        tr("暂无待验收成果","No work to review"),tr("暂无已验收任务","Nothing accepted yet")][i];
      return `<section class="lane lane-${i}" data-lane="${i}">
        <h2><span class="lane-icon">${i === 2 ? icon("review") : i === 3 ? icon("check") : ""}</span>${titles[i]}<small>${cards.length}</small></h2>
        ${cards.map(t=>renderCard(t,false)).join("") || (add ? "" : `<div class="lane-empty">${text}</div>`)}
        ${add ? `<button class="add-task" data-act="dispatch">${icon("plus")}${tr("添加任务","Add task")}</button>` : ""}
      </section>`;
    }).join("");
  if (target.cachedHTML !== html) {
    const focused = document.activeElement?.dataset.id;
    target.innerHTML = target.cachedHTML = html;
    if (focused) target.querySelector(`[data-id="${focused}"]`)?.focus({preventScroll:true});
    studio.paintFaces();
  }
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
      <span class="sub">${size}</span><a href="${esc(href)}" download title="${tr('下载附件','Download')}" aria-label="${tr('下载','Download')} ${esc(f.name)}">${icon("download")}</a></div>`;
  }).join("");
}
function renderEvent(m, chat = false) {
  const action = m.task?.action;
  let content = m.text;
  if (!chat && action === "create" && content.startsWith(m.task.title)) content = content.slice(m.task.title.length).trim();
  if ((!chat || english) && action && action !== "create" && action !== "comment") {
    content = content.replace(/^(?:(?:已领取任务|开始执行任务|请求返工|已验收任务) #\d+|任务 #\d+ 已交付)。?/, "");
  }
  if (chat && english && action && !["create","comment"].includes(action)) content = [historyLabels[action],content].filter(Boolean).join(" · ");
  const related = chat && m.task ? `<button class="link" data-open="${m.task.id}">#${m.task.id} ${esc(m.task.title)}</button>` : "";
  return `<article class="event">${avatar(m.sender)}
    <div class="body"><div class="line"><b>${esc(m.sender)}</b>
      <span class="sub">${chat ? (m.to ? "→ " + esc(m.to) : tr("向全体成员","Everyone")) : historyLabels[action]}</span>
      <time title="${esc(m.created_at)}">${when(m.created_at)}</time></div>
      ${related}<p>${esc(content)}</p>${filesOf(m)}
      <div class="sub">${tr("消息","Message")} #${m.id}${!chat && m.to ? (m.recipient_acknowledged ? " · " + esc(m.to) + tr(" 已确认处理"," acknowledged") : tr(" · 已投递"," · Delivered")) : ""}</div>
    </div></article>`;
}
function renderDetail() {
  const t = state.detail;
  const area = $("#detail");
  if (!t || t.id !== state.selected) {
    area.cachedHTML = "";
    area.innerHTML = blank(tr("正在读取任务…","Loading task…"));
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
  const html = `<div class="detail-title">
    <div class="row"><span class="task-id">${tr("任务","Task")} #${t.id}</span>${pill(t.state)}</div>
    <h2>${esc(t.title)}</h2>
    <div class="meta">${avatar(t.creator)}<strong>${esc(t.creator)}</strong>${icon("arrow")}
      ${avatar(t.assignee)}<strong>${esc(t.assignee)}</strong>${t.reworks ? `<span>· ${tr("返工","Revisions")} ${t.reworks}</span>` : ""}</div>
    <div class="actions">
      ${needsReviewer ? `<span class="sub">${tr("接单成员和验收人相同，请先在 CLI 交接负责人。","Hand off the lead role in the CLI before reviewing your own assignment.")}</span>` :
        ops.map((op,i) => `<button class="${i === 0 && op !== "comment" ? "primary" : "secondary"}" data-op="${op}">${actions[op]}</button>`).join("")}
      ${artifacts ? `<button class="link" data-open="${t.id}">${tr("查看完整任务","Full task")}</button>` : ""}
    </div></div>
    <div class="timeline"><h3>${artifacts ? tr("历次交付","Submissions") : tr("任务动态","Activity")}</h3>
    ${events.map(m => renderEvent(m)).join("")}</div>`;
  if (area.cachedHTML !== html || !area.children.length) {
    area.innerHTML = area.cachedHTML = html;
    studio.paintFaces();
  }
}

function renderChat() {
  const log = $("#chat-log");
  const pinned = log.scrollHeight - log.scrollTop - log.clientHeight < 48;
  $("#compose").hidden = !state.joined;
  if (!state.joined) {
    log.innerHTML = blank(tr("加入会话后可收发消息","Join the session to send and read messages"), "chat") +
      (state.socket ? "" : `<button class="primary" data-act="join">${icon("enter")}${tr("加入会话","Join session")}</button>`);
    return;
  }
  log.innerHTML = state.messages.map(m => renderEvent(m, true)).join("") || blank(tr("暂无会话消息","No messages yet"), "chat");
  studio.paintFaces();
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
        nextUrl.search = new URLSearchParams({project: p.name, as: state.actor, lang: tr("zh", "en")}).toString();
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
        const previous = new Map(state.tasks.map(t => [t.id, t.latest_id]));
        for (const t of result.tasks) {
          if (previous.has(t.id) && previous.get(t.id) !== t.latest_id) studio.react(t.assignee);
        }
        state.tasks = result.tasks;
        renderList();
        const detail = state.selected ? await api(sessionPath("tasks") + "&id=" + state.selected) : null;
        if (run !== revision) continue;
        state.detail = detail;
        if (drawer.open) renderDetail();
      }
      $("#failure").hidden = true;
      if (run === revision) break;
    }
  } catch (error) {
    $("#failure").hidden = false;
    $("#failure").textContent = tr("读取项目失败 · ","Could not load project · ") + error.message;
  } finally { refreshing = false; }
}


function navigate(page, taskId = null) {
  if (!taskId) closeDetail();
  state.page = page;
  clearFilters();
  renderShell();
  if (taskId) pickTask(taskId);
  else refresh();
}
function pickTask(id) {
  state.selected = id;
  state.detail = null;
  renderDetail();
  if (!drawer.open) drawer.showModal();
  drawer.scrollTop = 0;
  refresh();
}
function byMember(name) {
  if (dialog.open) dialog.close();
  if (state.page === "chat") navigate("tasks");
  state.member = state.member === name ? "" : name;
  renderCrew();
  studio.react(name);
  renderList();
}
function form(title, fields, submit, onSubmit) {
  dialog.className = "";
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

const fileField = () => `<label>${tr("附件","Attachments")}<input name="files" type="file" multiple></label>`;
const filesFrom = fields => fields.getAll("files").filter(f => f.name);
function newProject() {
  form(tr("新建项目","New project"), `<label>${tr("项目名称","Project name")}<input name="project" maxlength="128" required autofocus></label>
    <label>${tr("负责人成员名","Lead name")}<input name="leader" maxlength="64" required placeholder="codex"></label>`,
    tr("创建并加入","Create and join"), async fields => {
      const project = fields.get("project").trim();
      const actor = fields.get("leader").trim();
      await api(sessionPath("create", actor, project), {});
      state.page = "tasks";
      switchContext(project, actor);
      connect();
    });
}
function addHelper() {
  dialog.close();
  const p = activeProject();
  form(tr("添加助手","Add helper"), `<label>${tr("助手名称","Helper name")}<input name="helper" maxlength="64" required autofocus placeholder="gemini"></label>
    <p class="sub">${tr("登记后可离线派单。助手需要自己加入会话才能实时接收消息。","You can assign work immediately. The helper joins separately for live messages.")}</p>`,
    tr("添加","Add"), async fields => {
      const name = fields.get("helper").trim();
      if (p.members.some(m => m.name === name)) throw new Error(tr("成员已存在","This member already exists"));
      await api(sessionPath("join", name, p.name), {});
      notify(tr("已添加助手 ","Helper added · ") + name);
    });
}
function join() {
  const p = activeProject();
  const members = p.members.map(m => option(m.name, m.name + (m.role === "master" ? tr(" · 负责人"," · Lead") : tr(" · 助手"," · Helper")))).join("");
  form(tr("加入会话","Join session"), `<label>${tr("成员身份","Member")}<select name="member">${members}<option value="">＋ ${tr("添加新助手","New helper")}</option></select></label>
    <label id="new-member" hidden>${tr("新助手名称","New helper name")}<input maxlength="64" name="name" placeholder="codex-2"></label>
    <p class="sub">${tr("加入后可以用该成员的身份处理任务、收发消息。","You can work on tasks and send messages as this member.")}</p>`, tr("确认加入","Join"), async fields => {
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
function taskForm(op, t = state.detail) {
  const p = activeProject();
  const dispatch = op === "create";
  if (dispatch && p.members.length < 2) return addHelper();
  const recipient = dispatch ? "" : master() ? t.assignee : p.master;
  const helpers = p.members.filter(m => m.role === "helper");
  const options = helpers.map(m => option(m.name, m.name + " · " + presence[m.presence])).join("");
  const intro = dispatch ? `<label>${tr("任务标题","Task title")}<input name="title" required maxlength="160" autofocus></label>
    <label>${tr("交给","Assign to")}<select name="assignee"><option value="">${tr("自动选择在线空闲助手","Auto · idle helpers online")}</option>${options}</select></label>` :
    `<p class="sub">#${t.id} ${esc(t.title)}<br>${tr("发给","To")} ${esc(recipient)}</p>`;
  const bodyLabel = {create:tr("任务范围及验收条件","Scope and acceptance criteria"),submit:tr("交付说明","Delivery notes"),
    rework:tr("返工意见","Requested changes"),comment:tr("留言","Comment")}[op] || tr("补充说明（可选）","Notes (optional)");
  const length = ["claim","begin","accept"].includes(op) ? 2 : 4;
  const notice = state.joined ? "" : `<p class="sub">${tr("提交时将加入会话，当前成员为 ","Submitting will join the session as ")}${esc(state.actor)}</p>`;
  const scope = sessionPath("tasks");
  form(actions[op], intro + `<label>${bodyLabel}<textarea name="text" rows="${length}"></textarea></label>` +
    fileField() + notice, actions[op], async (fields, operationKey) => {
      if (scope !== sessionPath("tasks")) throw new Error(tr("当前身份已变化，请重新打开操作。","Member changed. Reopen the form."));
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
      if (dispatch) clearFilters();
      studio.react(receipt.task.assignee);
      notify(`${actions[op]} · ${tr("任务","Task")} #${receipt.task.id} · ${tr("消息","Message")} #${receipt.id}`);
    });
  if (dispatch) {
    const selected = helpers.find(m => m.name === state.member);
    if (selected || !helpers.some(m => m.presence === "idle"))
      dialogForm.elements.assignee.value = (selected || helpers[0]).name;
  }
}
async function preview(button) {
  const path = button.dataset.file;
  dialog.className = "preview";
  $("#dialog-title").textContent = button.textContent;
  $("#dialog-body").textContent = tr("正在读取附件…","Loading attachment…");
  $("#dialog-error").hidden = true;
  dialogForm.onsubmit = event => event.preventDefault();
  dialog.showModal();
  const abort = new AbortController();
  dialog.addEventListener("close", () => abort.abort(), {once:true});
  try {
    const response = await fetch(path, {signal:abort.signal});
    if (!response.ok) throw new Error(tr("附件已不可用","Attachment unavailable"));
    if (Number(response.headers.get("Content-Length")) > 8 * 1024 * 1024) {
      abort.abort();
      $("#dialog-body").textContent = tr("附件超过 8 MiB，请下载后查看。","Over 8 MiB. Download this file to view it.");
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


function filterPanel(open) {
  $("#filters").hidden = !open;
  $("#filter-button").setAttribute("aria-expanded", String(open));
}
$("#project").onchange = event => switchContext(event.target.value, null);
$("#actor").onchange = event => switchContext(state.project, event.target.value);
$("#query").oninput = event => {
  state.query = event.target.value;
  renderList();
};
$("#status-filter").onchange = event => {
  state.filter = event.target.value;
  renderList();
};
$("#member-filter").onchange = event => {
  state.member = event.target.value;
  renderList();
  renderCrew();
};
document.addEventListener("keydown", event => {
  if (event.key === "Escape") filterPanel(false);
  if (event.key === "/" && !event.ctrlKey && !event.metaKey && !dialog.open && !drawer.open &&
      !event.target.matches("input,select,textarea") && $("#query").offsetWidth) {
    event.preventDefault();
    $("#query").focus();
  }
});
drawer.oncancel = e => { e.preventDefault(); closeDetail(); };
document.addEventListener("click", event => {
  if (!event.target.closest("#filter-wrap")) filterPanel(false);
  if (event.target === drawer || event.target === dialog) {
    const rect = event.target.getBoundingClientRect();
    if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom)
      event.target === drawer ? closeDetail() : dialog.close();
    return;
  }
  const button = event.target.closest("button");
  if (!button) return;
  const d = button.dataset;
  if (d.nav) return navigate(d.nav);
  if (d.open) return navigate("tasks", Number(d.open));
  if (d.id) return pickTask(Number(d.id));
  if (d.member) return byMember(d.member);
  if (d.view) {
    state.view = d.view;
    save("view", state.view);
    renderList();
    return;
  }
  if (d.op) return taskForm(d.op);
  switch (d.act) {
    case "language":
      english = !english;
      save("lang", tr("zh","en"));
      localize();
      sceneSettings();
      refresh();
      break;
    case "night": case "motion": case "collapse": {
      const key = {night:"night", motion:"paused", collapse:"collapsed"}[d.act];
      state[key] = !state[key];
      save(key, Number(state[key]));
      sceneSettings();
      break;
    }
    case "roster": showTeam(); break;
    case "next-crew": state.crewPage++; renderCrew(); break;
    case "filter": filterPanel($("#filters").hidden); break;
    case "clear": clearFilters(); renderList(); renderCrew(); filterPanel(false); break;
    case "close": dialog.close(); break;
    case "close-detail": closeDetail(); break;
    case "new-project": newProject(); break;
    case "join": join(); break;
    case "add-helper": addHelper(); break;
    case "leave": leave(); refresh(); notify(tr("已退出网页会话","Left the web session")); break;
    case "dispatch": taskForm("create"); break;
    case "preview": preview(button); break;
  }
});

// A drop only proposes a transition. The form still requires confirmation and checks latest_id.
let moving = null;
function endDrag() {
  moving = null;
  document.querySelectorAll(".lane.allowed,.lane.over").forEach(el => el.classList.remove("allowed","over"));
}
$("#tasks").ondragstart = e => {
  const card = e.target.closest(".task");
  if (!card?.draggable) return e.preventDefault();
  moving = state.tasks.find(t=>t.id === Number(card.dataset.id));
  e.dataTransfer.setData("text/plain", "#" + moving.id);
  e.dataTransfer.effectAllowed = "move";
  for (const i of Object.keys(moveOptions(moving))) $(`[data-lane="${i}"]`).classList.add("allowed");
};
$("#tasks").ondragover = e => {
  const lane = e.target.closest(".lane.allowed");
  document.querySelectorAll(".lane.over").forEach(el => el.classList.toggle("over",el === lane));
  if (!moving || !lane) return;
  e.preventDefault();
  lane.classList.add("over");
};
$("#tasks").ondrop = e => {
  const lane = e.target.closest(".lane.allowed");
  if (!moving || !lane) return;
  e.preventDefault();
  const t = moving, action = moveOptions(t)[lane.dataset.lane];
  endDrag();
  if (action) taskForm(action,t);
};
document.addEventListener("dragend",endDrag);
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

localize();
sceneSettings();
const live = new EventSource("/api/updates");
live.onmessage = () => {
  state.live = true;
  renderNetwork();
  refresh();
};
live.onerror = () => { state.live = false; renderNetwork(); };
refresh();
