import { api, apiPin, attempt, closeModal, h, icon, listen, markdown, modal, size, toast, when } from "./lib.js";
import { pages } from "./pages.js";

export const S = { page: "assistant", conv: null, msgs: [], task: null, events: [], stream: {}, voice: { state: "STOPPED", level: 0 }, model: null, st: null, approval: null, waiting: [], connected: true, side: false, draft: "" };
const $ = id => document.getElementById(id);
const FINAL = ["COMPLETED", "PARTIALLY_COMPLETED", "FAILED", "BLOCKED_BY_POLICY", "CANCELLED", "TIMED_OUT"];
export const WORDS = { RECEIVED: "Received", CLASSIFYING: "Understanding", RETRIEVING_MEMORY: "Retrieving memory", PLANNING: "Planning", NEEDS_CLARIFICATION: "Waiting for your answer", VALIDATING: "Checking permissions", NEEDS_APPROVAL: "Waiting for your approval", PIN_REQUIRED: "Waiting for your PIN", APPROVED: "Approved", EXECUTING: "Working", VERIFYING: "Checking the result", COMPLETED: "Done", PARTIALLY_COMPLETED: "Partly done", FAILED: "Failed", BLOCKED_BY_POLICY: "Not allowed", CANCEL_REQUESTED: "Stopping", CANCELLED: "Stopped", TIMED_OUT: "Timed out" };
export const VOICE = { IDLE: "Microphone off", STOPPED: "Microphone off", STARTING: "Opening the microphone", HOTKEY_ACTIVATED: "Microphone active", STANDBY: "Listening for wake word", WAKE_WORD_LISTENING: "Listening for wake word", WAKE_DETECTED: "Hey JARVIS detected", ACTIVE_SESSION: "Active conversation", LISTENING: "Recording", TRANSCRIBING: "Writing it down", RETRIEVING_MEMORY: "Retrieving memory", CLARIFYING: "Waiting for your answer", THINKING: "Thinking", PLANNING: "Planning", WAITING_FOR_APPROVAL: "Waiting for your approval", WAITING_FOR_PIN: "Waiting for your PIN", EXECUTING: "Working", VERIFYING: "Checking", SPEAKING: "Speaking", INTERRUPTED: "Interrupted", SESSION_TIMEOUT: "Returning to standby", RETURNING_TO_STANDBY: "Returning to standby", ERROR: "Microphone error", SHUTDOWN: "Closing", SHUTTING_DOWN: "Closing" };
export const tone = s => s === "COMPLETED" ? "ok" : ["FAILED", "TIMED_OUT"].includes(s) ? "bad" : ["PARTIALLY_COMPLETED", "BLOCKED_BY_POLICY"].includes(s) ? "warn" : FINAL.includes(s) ? "" : "blue";
const busy = () => S.task && !FINAL.includes(S.task.state);

const NAV = [["assistant", "Assistant", "chat"], ["career", "Career", "book"], ["history", "Conversations", "clock"], ["documents", "Documents", "doc"], ["research", "Web research", "globe"], ["activity", "Activity", "list"], null,
  ["apps", "Applications", "app"], ["folders", "Folders", "folder"], ["projects", "Projects", "code"], ["memory", "Memory", "book"], null,
  ["voice", "Voice", "mic"], ["model", "AI model", "chip"], ["security", "Permissions", "shield"], ["pin", "PIN", "key"], ["diagnostics", "Diagnostics", "pulse"], ["openjarvis", "OpenJarvis", "out"], ["about", "About", "info"]];

export function go(page) { S.page = page; S.side = false; nav(); render(); $("main").focus({ preventScroll: true }); $("main").scrollTop = 0; }
function nav() { $("nav").replaceChildren(...NAV.map(n => n ? h("button", { type: "button", title: n[1], "aria-current": S.page === n[0] ? "page" : null, onclick: () => go(n[0]) }, icon(n[2]), h("span", {}, n[1])) : h("div.gap"))); }

export function top() {
  const m = S.model, v = S.voice, live = v.state === "LISTENING" || v.state === "ACTIVE_SESSION";
  const rem = v.active_remaining_s > 0 ? ` · ${Math.floor(v.active_remaining_s / 60)}:${String(v.active_remaining_s % 60).padStart(2, "0")}` : "";
  const pn = m?.provider === "Ollama (Local)" ? "Ollama" : "Gemini";
  const mt = !S.connected ? "Reconnecting" : !m ? "Checking AI" : !m.configured ? "Add your Gemini key" : m.status === "connected" ? `${pn} connected` : m.status === "unchecked" ? `${pn} not checked yet` : m.ready ? `${pn} had a problem` : `${pn} isn't working`;
  const vt = (VOICE[v.state] || "Microphone") + rem;
  $("top").replaceChildren(
    h("div.brand", {}, h("img", { src: "/static/icon.svg", alt: "" }), "JARVIS"),
    h("button.pill.opt", { type: "button", title: "AI model: " + mt, onclick: () => go("model") }, h("span.dot", { class: !S.connected || (m?.configured && !m.ready) ? "bad" : m?.status === "connected" ? "ok" : "warn" }), h("span", {}, mt)),
    h("button.pill.opt", { type: "button", class: live ? "live" : "", title: vt, onclick: () => go("voice") }, icon("mic"), h("span", {}, vt)),
    h("button.icon", { type: "button", title: v.muted ? "Turn my voice on" : "Mute my voice", "aria-label": v.muted ? "Turn JARVIS's voice on" : "Mute JARVIS's voice", "aria-pressed": String(!!v.muted), onclick: attempt(async () => { await api("voice/mute", { on: !v.muted }); v.muted = !v.muted; top(); }) }, icon(v.muted ? "mute" : "sound")),
    h("button.icon", { type: "button", title: "Settings", "aria-label": "Settings", onclick: () => go("model") }, icon("gear")),
    h("button.icon.task-toggle", { type: "button", title: "Current task", "aria-label": "Show the current task", "aria-expanded": String(S.side), onclick: () => { S.side = !S.side; $("app").classList.toggle("side-open", S.side); top(); } }, icon("panel")),
    h("button.btn", { type: "button", onclick: openOriginal }, icon("out"), "OpenJarvis"));
  let hud = document.getElementById("wake-hud");
  const showHud = ["WAKE_DETECTED", "LISTENING", "ACTIVE_SESSION", "SPEAKING", "THINKING", "TRANSCRIBING"].includes(v.state) || v.active_remaining_s > 0;
  if (showHud) {
    const mode = v.state === "LISTENING" ? "listening" : v.state === "SPEAKING" ? "speaking" : v.state === "WAKE_DETECTED" ? "wake" : "working";
    if (!hud) {
      hud = h("div.wake-hud", { id: "wake-hud", role: "status" });
      document.body.appendChild(hud);
    }
    hud.replaceChildren(
      h("div.orb", { "data-state": mode, style: `--lvl:${v.level || 0}` }, h("i"), h("i"), h("i")),
      h("div", {}, h("strong", {}, VOICE[v.state] || "JARVIS"), rem ? h("div.muted.small", {}, `Active${rem}`) : null));
  } else if (hud) {
    hud.remove();
  }
}

export const openOriginal = attempt(async () => {
  const s = await api("openjarvis");
  if (s.url) return api("open-link", { path: s.url });
  if (!s.configured) { go("openjarvis"); return toast("Choose your OpenJarvis folder first."); }
  if (s.phase !== "starting") await apiPin("openjarvis/start", {});
  S.openWhenReady = true; go("openjarvis");
});

// ---- assistant ----
const QUICK = [["app", "Open application", () => pickRegistered("apps")], ["search", "Find file", () => prefill("Find ")], ["code", "Open project", () => pickRegistered("projects")], ["doc", "Read document", pickDocument],
  ["globe", "Research web", () => prefill("Research ")], ["screen", "Explain screen", () => ask("Explain my screen", "EXPLAIN_SCREEN")], ["pulse", "System overview", () => ask("System overview", "SYSTEM_STATUS")]];
function prefill(t) { S.draft = t; const b = $("box"); if (b) { b.value = t; b.focus(); b.setSelectionRange(t.length, t.length); grow(b); } }
const grow = b => { b.style.height = "auto"; b.style.height = Math.min(160, b.scrollHeight) + "px"; const s = $("send"); if (s) s.disabled = !b.value.trim(); };

async function pickRegistered(kind) {
  try {
    const rows = (await api(kind))[kind], one = kind === "apps" ? "application" : "project";
    if (!rows.length) return modal(`No ${one}s yet`, [h("p.muted", {}, `JARVIS only opens ${one}s you've added yourself.`), h("div.row.end", {}, h("button.btn", { onclick: closeModal }, "Not now"), h("button.btn.main", { onclick: () => { closeModal(); go(kind); } }, `Add ${one}s`))]);
    modal(`Open which ${one}?`, h("div.list", {}, rows.map(r => h("button.item", { onclick: () => { closeModal(); ask("Open " + r.name, kind === "apps" ? "OPEN_APPLICATION" : "OPEN_PROJECT", { [kind === "apps" ? "app_id" : "project_id"]: r.id }); } }, icon(kind === "apps" ? "app" : "code"), h("div.grow", {}, h("div.name", {}, r.name), h("div.path", {}, r.path))))));
  } catch (e) { toast(e.message); }
}
export async function pickDocument() {
  try {
    const { files } = await api("documents/recent");
    if (!files.length) return modal("No documents yet", [h("p.muted", {}, "JARVIS reads documents only from folders you approve. Approve one that contains documents first."), h("div.row.end", {}, h("button.btn", { onclick: closeModal }, "Not now"), h("button.btn.main", { onclick: () => { closeModal(); go("folders"); } }, "Choose folders"))]);
    modal("Read which document?", h("div.list", {}, files.slice(0, 20).map(f => h("button.item", { onclick: () => { closeModal(); ask("Read " + f.name, "READ_FILE", { path: f.path }); } }, icon("doc"), h("div.grow", {}, h("div.name", {}, f.name), h("div.path", {}, f.folder)), h("span.muted.small", {}, when(f.modified))))));
  } catch (e) { toast(e.message); }
}

export async function ask(text, intent, params, source) {
  text = text.trim(); if (!text) return;
  if (S.page !== "assistant") go("assistant");
  try { const r = await api("ask", { text, conversation_id: S.conv, intent, params: params || {}, source: source || (intent ? "button" : "typed") }); S.conv = r.conversation_id; S.draft = ""; const b = $("box"); if (b) { b.value = ""; grow(b); } }
  catch (e) { if (e.code === "PIN_IN_CHAT") { S.draft = ""; const b = $("box"); if (b) { b.value = ""; grow(b); } } toast(e.message); }
}
export const stopAll = attempt(async () => { await api("stop", {}); });
export async function openConversation(id) { const c = await api("conversations/" + id); S.conv = id; S.msgs = c.messages; S.stream = {}; go("assistant"); }
export function newConversation() { S.conv = null; S.msgs = []; S.stream = {}; S.draft = ""; go("assistant"); $("box")?.focus(); }

const fileRow = f => h("div.item", {}, icon("doc"), h("div.grow", {}, h("div.name", {}, f.name), h("div.path", {}, f.folder), f.snippet ? h("div.small", {}, `Line ${f.line}: ${f.snippet}`) : null), h("span.muted.small", {}, size(f.size)), h("button.btn.quiet", { onclick: () => ask("Open " + f.name, "OPEN_FILE", { path: f.path }) }, "Open"), /^(pdf|docx|xlsx|pptx|csv|txt|md)$/.test(f.type) ? h("button.btn.quiet", { onclick: () => ask("Summarise " + f.name, "SUMMARIZE_DOCUMENT", { path: f.path }) }, "Summarise") : null);
const notes = n => n?.length ? h("div.note.warn", {}, n.map(x => h("div", {}, x))) : null;
const table = rows => h("div.scroll", { tabindex: 0 }, h("table", {}, rows.map((r, i) => h("tr", {}, r.map(c => h(i ? "td" : "th", {}, c))))));
export const link = (url, text) => h("button.btn.quiet", { onclick: attempt(() => api("open-link", { path: url })) }, text);
export function meter(label, used, total, text) { const p = Math.min(100, 100 * used / total); return h("div.stack", { vars: { gap: "5px" } }, h("div.row.between.small", {}, h("span", {}, label), h("span.muted", {}, text)), h("div.meter", { role: "img", "aria-label": `${label}: ${text}` }, h("i", { class: p > 88 ? "high" : "", vars: { width: p + "%" } }))); }
export const systemView = s => h("div.stack", {}, meter("Processor", s.cpu, 100, `${Math.round(s.cpu)}% of ${s.cores} threads`), meter("Memory", s.ram_used, s.ram_total, `${size(s.ram_used)} of ${size(s.ram_total)}`), s.gpus.map(g => meter(g.name, g.memory_used, g.memory_total, `${size(g.memory_used)} of ${size(g.memory_total)} video memory`)), s.disks.map(d => meter("Disk " + d.name, d.used, d.total, `${size(d.free)} free of ${size(d.total)}`)), s.gpus.length ? null : h("p.muted.small", {}, "No NVIDIA graphics card was detected."), s.battery ? h("p.muted.small", {}, `Battery ${s.battery.percent}%${s.battery.charging ? ", charging" : ""}`) : null);

function block(b, el) {
  switch (b.kind) {
    case "files": return h("div.block", {}, h("div.list", {}, b.files.map(fileRow)));
    case "choices": return b.choices.length ? h("div.block", {}, h("div.list", {}, b.choices.map(c => h("button.item", { onclick: () => ask(c.label, c.intent, c.params, "choice") }, h("div.grow", {}, h("div.name", {}, c.label), c.detail ? h("div.path", {}, c.detail) : null))))) : null;
    case "sources": return h("div.stack", {}, notes(b.notes), h("div.block", {}, h("div.list", {}, b.sources.map(s => h("div.item", { "data-src": s.n }, h("span.tag.blue", {}, s.n), h("div.grow", {}, h("div.name", {}, s.title), h("div.path", {}, [s.publisher, s.published ? "published " + s.published : "no date", "read " + when(Date.parse(s.retrieved) / 1000)].join(", "))), s.primary ? h("span.tag.ok", {}, "Official") : null, s.stale ? h("span.tag.warn", {}, "Older") : null, link(s.url, "Open"))))));
    case "document": return h("div.stack", {}, notes(b.notes), b.body ? h("details", { open: true }, h("summary", {}, "Text from " + b.file.name), h("pre.log", { tabindex: 0 }, b.body)) : null, h("div.row", {}, h("button.btn", { onclick: () => ask("Summarise " + b.file.name, "SUMMARIZE_DOCUMENT", { path: b.file.path }) }, "Summarise"), h("button.btn", { onclick: () => askDoc(b.file) }, "Ask about it"), h("button.btn", { onclick: () => ask("Tables in " + b.file.name, "EXTRACT_TABLES", { path: b.file.path }) }, "Tables"), h("button.btn", { onclick: () => ask("Compare " + b.file.name, "COMPARE_DOCUMENTS", { path: b.file.path }) }, "Compare")));
    case "tables": return h("div.stack", {}, notes(b.notes), b.tables.map(t => h("div.block.pad", {}, h("h3", {}, t.ref), table(t.rows), t.total > t.rows.length ? h("p.muted.small", {}, `Showing ${t.rows.length} of ${t.total} rows.`) : null)));
    case "compare": return h("div.stack", {}, notes(b.notes), h("div.two", {}, [["a", "only_a"], ["b", "only_b"]].map(([n, k]) => h("details.block.pad", {}, h("summary", {}, "Only in " + b[n]), h("pre.log", { tabindex: 0 }, b[k].join("\n") || "Nothing")))));
    case "system": return h("div.block.pad", {}, systemView(b));
    case "storage": return h("div.block.pad.stack", {}, h("h3", {}, "By type"), b.types.map(t => meter(t.name[0].toUpperCase() + t.name.slice(1), t.size, b.total || 1, size(t.size))), h("h3", {}, "Largest files"), h("div.list", {}, b.largest.map(fileRow)));
    case "duplicates": return b.groups.length ? h("div.stack", {}, b.groups.slice(0, 20).map(g => h("div.block.pad", {}, h("h3", {}, `${g.files.length} copies, ${size(g.size)} each`), g.files.map(f => h("div.path", {}, f.path))))) : null;
    case "activity": return h("div.block", {}, h("div.list", {}, b.tasks.map(taskRow)));
    case "memory": return h("div.block", {}, h("div.list", {}, b.items.map(m => h("div.item", {}, h("div.grow", {}, m.text), h("span.tag", {}, m.kind)))));
    case "launch": return null;
    case "run": return h("div.stack", {}, h("div.row", {}, b.url ? h("button.btn", { onclick: attempt(() => api("open-link", { path: b.url })) }, "Open " + b.url) : null, b.log == null ? h("button.btn", { onclick: () => ask("Stop " + b.name, "STOP_OWNED_PROCESS", { project_id: b.project_id }) }, "Stop it") : null), b.log ? h("pre.log", { tabindex: 0 }, b.log) : null);
    case "screen": return h("div.stack", {}, notes(b.notes), h("details", {}, h("summary", {}, `What I read (${b.controls} controls, ${b.lines} lines)`), h("pre.log", { tabindex: 0 }, b.seen)));
    case "guide": { const [l, t, r, d] = b.frame, w = r - l, q = d - t; return h("div.mini", { role: "img", "aria-label": "Position in the window" }, h("i", { vars: { left: 100 * (b.rect[0] - l) / w + "%", top: 100 * (b.rect[1] - t) / q + "%", width: 100 * (b.rect[2] - b.rect[0]) / w + "%", height: 100 * (b.rect[3] - b.rect[1]) / q + "%" } })); }
  }
  return null;
}
export function askDoc(f) { const box = h("input", { "aria-label": "Your question", placeholder: "What would you like to know?" }); const send = () => { if (!box.value.trim()) return; closeModal(); ask(box.value, "ASK_DOCUMENT", { path: f.path, question: box.value }); }; box.onkeydown = e => { if (e.key === "Enter") send(); }; modal("Ask about " + f.name, [box, h("div.row.end", {}, h("button.btn", { onclick: closeModal }, "Cancel"), h("button.btn.main", { onclick: send }, "Ask"))]); }
export const taskRow = t => h("button.item", { onclick: attempt(async () => { S.task = await api("tasks/" + t.id); S.events = S.task.events; S.side = true; $("app").classList.add("side-open"); if (S.page !== "assistant") modal("Task details", taskView(S.task, S.events), { wide: true }); side(); }) }, h("div.grow", {}, h("div.name", {}, t.request), h("div.path", {}, when(t.created))), h("span.tag", { class: tone(t.state) }, WORDS[t.state]));

function message(m) {
  if (m.role === "user") return h("div.msg.user", {}, m.text);
  const el = h("div.msg.assistant"), blocks = m.extra?.blocks || [], src = blocks.some(b => b.kind === "sources");
  el.append(markdown(m.text, src ? n => { const t = el.querySelector(`[data-src="${n}"]`); t?.scrollIntoView({ block: "center", behavior: "smooth" }); t?.querySelector("button")?.focus({ preventScroll: true }); } : null), ...blocks.map(b => block(b, el)).filter(Boolean));
  return el;
}
const orbState = () => S.voice.state === "LISTENING" ? "listening" : S.voice.speaking ? "speaking" : busy() || S.voice.state === "TRANSCRIBING" ? "working" : "idle";
export function assistant() {
  const live = S.voice.state === "LISTENING", box = h("textarea", { id: "box", rows: 1, "aria-label": "Message JARVIS", placeholder: "Ask me anything", oninput: e => { S.draft = e.target.value; grow(e.target); }, onkeydown: e => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); ask(box.value); } } });
  box.value = S.draft;
  const mode = h("select", { "aria-label": "Mode", title: "How JARVIS acts", onchange: attempt(async e => { const el = document.querySelector(".composer select"), v = el.value; try { S.st.settings = await apiPin("settings", { changes: { mode: v } }); } finally { el.value = S.st.settings.mode; under(); } }) }, [["normal", "Normal"], ["dry_run", "Dry run"], ["guide", "Guide"], ["background", "Background"], ["controlled", "Controlled"]].map(([v, t]) => h("option", { value: v, selected: S.st?.settings.mode === v }, t)));
  const wrap = h("div.talk", {}, h("div.stream", { id: "stream" }), h("div.dock", {}, h("div.composer", {}, mode, box,
    h("button.icon", { id: "mic", type: "button", class: live ? "live" : "", "aria-label": live ? "Finish recording" : "Talk to JARVIS", title: live ? "Finish recording" : "Talk", onclick: attempt(() => api(S.voice.state === "LISTENING" ? "voice/finish" : "voice/listen", {})) }, icon("mic")),
    h("button.icon", { id: "halt", type: "button", "aria-label": "Stop everything", title: "Stop (Esc)", hidden: !(busy() || live || S.voice.speaking), onclick: stopAll }, icon("stop")),
    h("button.icon.send", { id: "send", type: "button", "aria-label": "Send", title: "Send", disabled: !S.draft.trim(), onclick: () => ask(box.value) }, icon("send"))), h("div.under", { id: "under" })));
  queueMicrotask(() => { messages(); under(); grow(box); if (S.page === "assistant" && $("modal").hidden) box.focus(); });
  return wrap;
}
function under() { const u = $("under"); if (!u) return; const m = S.st?.settings.mode; u.textContent = S.voice.state === "LISTENING" ? "Recording. Stop talking and I'll write it down." : S.voice.error || ({ dry_run: "Dry run: I'll explain what I'd do and change nothing.", guide: "Guide: I'll show you where to click.", background: "Background: I'll use other windows without moving your pointer, and ask first.", controlled: "Controlled: I can click and type after you approve each action." }[m] || (S.model && !S.model.ready ? (S.model.message || "Gemini isn't available.") + " Apps, files and system checks still work." : "")); }
function messages() {
  const s = $("stream"); if (!s) return;
  const pinned = s.scrollHeight - s.scrollTop - s.clientHeight < 120;
  if (!S.msgs.length) s.replaceChildren(h("div.hello", {}, h("div.orb", { id: "orb", "aria-hidden": "true", "data-state": orbState() }, h("i"), h("i"), h("i")), h("h1", {}, "Hey, I'm JARVIS. What can I help you with?"), h("div.quick", {}, QUICK.map(([i, t, f]) => h("button.btn", { type: "button", onclick: f }, icon(i), t)))));
  else {
    const st = busy() && S.task.conversation_id === S.conv ? S.stream[S.task.id] : null, wait = busy() && S.task.conversation_id === S.conv;
    s.replaceChildren(h("div", { role: "log", "aria-live": "polite" }, S.msgs.map(message), st ? h("div.msg.assistant", {}, markdown(st)) : wait ? h("p.muted", {}, WORDS[S.task.state] + "…") : null));
  }
  if (pinned || S.jump) { s.scrollTop = s.scrollHeight; S.jump = false; }
}

// ---- task panel ----
function taskView(t, ev) {
  const plan = t.plan || [], fin = FINAL.includes(t.state);
  return [h("section", {}, h("h2", {}, "Request"), h("p.req", {}, t.request), h("div.row", {}, h("span.tag", { class: tone(t.state) }, WORDS[t.state]), !fin ? h("button.btn.quiet", { onclick: attempt(() => api(`tasks/${t.id}/cancel`, {})) }, "Stop") : null)),
    plan.length ? h("section", {}, h("h2", {}, "Plan"), h("ol.steps", {}, plan.map(p => h("li", {}, h("span.dot", { class: { done: "ok", failed: "bad", "not allowed": "warn", unconfirmed: "warn", running: "now", "needs an answer": "warn" }[p.state] || "" }), h("span", {}, p.title, ["done", "running", "waiting"].includes(p.state) ? null : h("span.muted", {}, ` (${p.state})`)))))) : null,
    ev?.length ? h("section", {}, h("h2", {}, "Progress"), h("ul.steps", {}, ev.map(e => h("li", {}, h("span", {}, e.text), h("time", {}, new Date(e.created * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })))))) : null,
    t.scope || t.approval !== "not_required" ? h("section", {}, h("h2", {}, "Permission"), h("dl.facts", {}, t.scope ? [h("dt", {}, "Limited to"), h("dd", {}, t.scope)] : null, t.approval !== "not_required" ? [h("dt", {}, "Approval"), h("dd", {}, t.approval)] : null)) : null,
    t.verification ? h("section", {}, h("h2", {}, "Checked"), h("p.small", {}, t.verification)) : null, t.error ? h("section", {}, h("h2", {}, "Problem"), h("p.small", {}, t.error)) : null];
}
let recent = [];
export async function loadRecent() { try { recent = (await api("tasks?limit=6")).tasks; side(); } catch { /* shown when back online */ } }
export function side() {
  $("app").classList.toggle("no-side", S.page !== "assistant"); $("app").classList.toggle("side-open", S.side && S.page === "assistant");
  const a = S.approval;
  $("side").replaceChildren(h("button.icon.close", { "aria-label": "Close", onclick: () => { S.side = false; side(); top(); } }, icon("x")),
    ...(a ? [h("section.note", {}, h("h2", {}, a.title), h("button.btn.main", { onclick: () => showApproval(a) }, "Review"))] : []),
    ...(S.task ? taskView(S.task, S.events).filter(Boolean) : [h("section", {}, h("h2", {}, "Current task"), h("p.muted.small", {}, "The plan and each step will appear here while I work."))]),
    recent.some(t => t.id !== S.task?.id) ? h("section", {}, h("h2", {}, "Recent"), h("div.list", {}, recent.filter(t => t.id !== S.task?.id).slice(0, 5).map(taskRow))) : "");
}
let clock = null;
function nextApproval(done) { if (S.approval?.id !== done) return; clearInterval(clock); S.approval = S.waiting.shift() || null; closeModal(); side(); if (S.approval) showApproval(S.approval); }  // several can wait at once
function expiredBox(done) { if (S.approval?.id !== done) return; clearInterval(clock); S.approval = S.waiting.shift() || null; side(); modal("That approval expired", [h("p.muted", {}, "Nothing was done or sent. If you still want it, ask JARVIS again."), h("div.row.end", {}, h("button.btn.main", { onclick: closeModal }, "Close"))]); }
function showApproval(a) {
  clearInterval(clock);
  const pin = a.needs_pin ? h("input.pin", { type: "password", inputmode: "numeric", maxlength: 12, autocomplete: "off", "aria-label": "Your PIN" }) : null, err = h("p.note.bad", { hidden: true, role: "alert" }), left = h("span.muted.small", {});
  const answer = async granted => {
    const v = pin?.value || null; if (pin) pin.value = "";
    try { await api("approvals/" + a.id, { fingerprint: a.fingerprint, granted, pin: v }); clearInterval(clock); nextApproval(a.id); }
    catch (e) { if (e.code === "APPROVAL_EXPIRED") return expiredBox(a.id); if (/APPROVAL_/.test(e.code || "")) { clearInterval(clock); nextApproval(a.id); return toast(e.message); } if (e.details?.needs_setup) { clearInterval(clock); closeModal(); go("pin"); return toast(e.message); } err.textContent = e.message; err.hidden = false; pin?.focus(); }
  };
  if (pin) pin.onkeydown = e => { if (e.key === "Enter") answer(true); };
  const tick = () => { const s = Math.round(a.expires - Date.now() / 1000); if (s <= 0) return expiredBox(a.id); left.textContent = `Expires in ${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
  modal(a.title, [h("dl.facts", {}, a.disclosure.map(d => [h("dt", {}, d.label), h("dd", {}, d.value)])), a.preview ? h("details", { open: true }, h("summary", {}, "Exactly what will be sent"), h("pre.log.preview", { tabindex: 0 }, a.preview)) : null,
    pin && S.st?.pin.needs_setup ? h("p.note.warn", {}, "Choose a PIN first, on the PIN screen.") : null, h("div.foot", {}, pin ? h("label.field", {}, h("span", {}, "PIN"), pin) : null, err, h("div.row.between", {}, left, h("div.row", {}, h("button.btn", { onclick: () => answer(false) }, "Don't allow"), h("button.btn.main", { onclick: () => answer(true) }, a.preview ? "Send once" : "Allow once"))))], { sticky: true, wide: !!a.preview });
  $("modal").onkeydown = (k => e => { if (e.key === "Escape") { e.preventDefault(); answer(false); } else k(e); })($("modal").onkeydown);
  tick(); clock = setInterval(tick, 1000);
}

// ---- rendering and events ----
let ticket = 0;
export async function render() {
  const mine = ++ticket, m = $("main"); side();
  if (S.page === "assistant") return m.replaceChildren(assistant());
  try { const el = await pages[S.page](); if (mine === ticket) m.replaceChildren(el); }
  catch (e) { if (mine === ticket) m.replaceChildren(h("div.page", {}, h("div.note.bad", {}, e.message), h("div", {}, h("button.btn", { onclick: render }, "Try again")))); }
}
export async function refreshModel() { try { S.model = await api("model"); } catch { S.model = null; } top(); under(); }
export async function refreshState() { S.st = await api("state"); S.voice = S.st.voice; top(); under(); }
let painting = false;
const paint = () => { if (!painting) { painting = true; requestAnimationFrame(() => { painting = false; messages(); }); } };
function onEvent(e) {
  if (e.type === "message") { const m = e.message; if (S.conv === null && m.role === "user") S.conv = m.conversation_id; if (m.conversation_id === S.conv && !S.msgs.some(x => x.id === m.id)) { S.msgs.push(m); if (m.role === "user") S.jump = true; if (m.role === "assistant") delete S.stream[m.task_id]; messages(); } }
  else if (e.type === "task") { const fresh = S.task?.id !== e.task.id; if (fresh) S.events = []; S.task = e.task; side(); if ($("halt")) $("halt").hidden = !busy(); if ($("orb")) $("orb").dataset.state = orbState(); messages(); if (FINAL.includes(e.task.state)) loadRecent(); }
  else if (e.type === "task_event") { if (e.task_id === S.task?.id) { S.events.push(e); side(); } }
  else if (e.type === "token") { S.stream[e.task_id] = (S.stream[e.task_id] || "") + e.text; paint(); }
  else if (e.type === "approval") { if (S.approval) { S.waiting.push(e.approval); return; } S.approval = e.approval; side(); showApproval(e.approval); }
  else if (e.type === "approval_closed") { S.waiting = S.waiting.filter(a => a.id !== e.id); if (S.approval?.id === e.id) { if (e.state === "expired" && !FINAL.includes(S.task?.state)) expiredBox(e.id); else { clearInterval(clock); nextApproval(e.id); } } }
  else if (e.type === "voice") { const was = S.voice.state, dl = S.voice.downloading; Object.assign(S.voice, e); const o = $("orb"); if (o) { o.style.setProperty("--lvl", Math.min(1, e.level * 7)); o.dataset.state = orbState(); } if (was !== e.state) { top(); const b = $("mic"); if (b) { const l = e.state === "LISTENING"; b.classList.toggle("live", l); b.setAttribute("aria-label", l ? "Finish recording" : "Talk to JARVIS"); } } if ($("halt")) $("halt").hidden = !(busy() || e.state === "LISTENING" || e.speaking); under(); if (dl !== e.downloading && S.page === "voice") render(); }
  else if (e.type === "transcript") { if (e.review) { if (S.page !== "assistant") go("assistant"); setTimeout(() => prefill(e.text), 0); toast("Check what I heard, then press Enter."); } }
  else if (e.type === "settings") refreshState().then(() => { const s = document.querySelector(".composer select"); if (s) s.value = S.st.settings.mode; }).catch(() => {});
  else if (e.type === "openjarvis") { if (e.url && S.openWhenReady) { S.openWhenReady = false; api("open-link", { path: e.url }).catch(x => toast(x.message)); } if (S.page === "openjarvis") render(); else if (e.phase === "failed") toast(e.message); }
  else if (e.type === "notice") toast(e.text);
}
document.addEventListener("keydown", e => { if (e.key === "Escape" && $("modal").hidden && (busy() || S.voice.speaking || S.voice.state === "LISTENING")) { e.preventDefault(); stopAll(); } });

nav(); top();
try {
  await refreshState(); render(); refreshModel(); loadRecent();
  if (S.st.pin.needs_setup || !S.st.setup_done) pages.welcome();
} catch (e) { $("main").replaceChildren(h("div.page", {}, h("div.note.bad", {}, e.message))); }
let first = true;
listen(onEvent, ok => { S.connected = ok; top(); if (ok && !first) { refreshState().catch(() => {}); if (S.conv) api("conversations/" + S.conv).then(c => { S.msgs = c.messages; messages(); }).catch(() => {}); if (S.task) api("tasks/" + S.task.id).then(t => { S.task = t; S.events = t.events; if (t.pending_approval) { S.approval = t.pending_approval; showApproval(S.approval); } side(); }).catch(() => {}); } first = false; });
setInterval(() => { if (!document.hidden) refreshModel(); }, 20000);
