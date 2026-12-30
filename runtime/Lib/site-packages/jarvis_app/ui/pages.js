import { api, apiPin, attempt, closeModal, confirmBox, h, icon, markdown, modal, size, toast, when } from "./lib.js";
import { S, ask, askDoc, go, link, newConversation, openConversation, openOriginal, pickDocument, refreshModel, refreshState, render, systemView, taskRow, tone, VOICE, WORDS } from "./app.js";

const page = (title, sub, actions, ...kids) => h("div.page", {}, h("header", {}, h("div", {}, h("h1", {}, title), sub ? h("p", {}, sub) : null), actions ? h("div.row", {}, actions) : null), ...kids);
const card = (title, ...kids) => h("section.card", {}, title ? h("h2", {}, title) : null, h("div.stack", {}, kids));
const btn = (t, fn, cls = "") => h("button.btn", { type: "button", class: cls, onclick: attempt(fn) }, t);
const field = (label, input, hint) => h("label.field", {}, h("span", {}, label), input, hint ? h("small", {}, hint) : null);
const save = async changes => { await apiPin("settings", { changes }); await refreshState(); };
const toggle = (label, hint, on, fn) => { const i = h("input", { type: "checkbox", role: "switch", checked: on, onchange: async () => { try { await fn(i.checked); } catch (e) { i.checked = !i.checked; if (!e.silent) toast(e.message); } } }); return h("label.switch", {}, h("span", {}, label, hint ? h("small", {}, hint) : null), i); };
const none = t => h("p.empty", {}, t);

const secret = () => h("input", { type: "password", inputmode: "numeric", autocomplete: "off", maxlength: 12 });
function pinForm(done, first) {
  const cur = secret(), a = secret(), b = secret(), err = h("p.note.bad", { hidden: true, role: "alert" });
  const go_ = async () => { err.hidden = true; try { if (a.value !== b.value) throw new Error("The two PINs don't match."); const r = await api(first ? "pin/setup" : "pin", first ? { new: a.value } : { current: cur.value, new: a.value }); cur.value = a.value = b.value = ""; await refreshState(); toast(r.weak ? "Your PIN is set. It's short or simple, so consider 6 or more mixed digits." : "Your PIN is set."); done?.(); } catch (e) { err.textContent = e.message; err.hidden = false; } };
  return h("form.stack", { onsubmit: e => { e.preventDefault(); go_(); } }, first ? null : field("Current PIN", cur), h("div.two", {}, field(first ? "PIN" : "New PIN", a, "4 to 12 digits"), field("The same again", b)), err, h("div.row.end", {}, h("button.btn.main", { type: "submit" }, first ? "Set PIN" : "Change PIN")));
}
function keyForm(done) {
  const k = h("input", { type: "password", autocomplete: "off", spellcheck: "false", "aria-label": "Gemini key" }), out = h("div");
  const save_ = async () => { const v = k.value.trim(); if (!v) return; k.value = ""; await apiPin("model/key", { key: v }); out.replaceChildren(h("p.muted", {}, "Saved. Asking Gemini for a reply…")); await check(out); done?.(); };
  return h("div.stack", {}, field("Gemini key", k, "From Google AI Studio. If a key was ever pasted in a chat or email, revoke it and make a new one."), h("div.row", {}, link("https://aistudio.google.com/apikey", "Get a key"), btn("Save and check", save_, "main")), out);
}
async function check(out) {
  const r = await api("model/check", {}); await refreshModel();
  out.replaceChildren(h("div.note", { class: r.status === "connected" ? "" : "bad" }, r.message), r.status === "connected" ? h("p.muted.small", {}, `${r.model} answered in ${r.latency_ms} ms.`) : "");
}
const privacy = () => h("ul.stack", { vars: { "padding-left": "20px", gap: "6px" } }, ["Your typed and spoken questions go to Google Gemini as text. Passwords and keys that JARVIS recognises are removed first.", "Documents, window text and saved memories go only after you see the exact text and enter your PIN, every time.", "Your voice is turned into text on this computer. Recordings are never sent or saved.", "On Google's free plan, Google may use what you send to improve its products. On a paid plan it doesn't."].map(t => h("li", {}, t)));

function profileForm(p, prof) {
  const name = h("input", { value: p.name }), exe = h("input", { value: prof?.exe || "" }), args = h("textarea", { rows: 4 }, (prof?.args || []).join("\n")), env = h("input", { value: (prof?.env || []).join(", ") }), ready = h("input", { value: prof?.ready_url || "", placeholder: "http://127.0.0.1:3000" }), wait = h("input", { type: "number", min: 5, max: 600, value: String(prof?.timeout || 60) });
  const pre = prof?.prerequisites || "";
  modal(p.id ? "Edit " + p.name : "Add " + p.name, [h("p.path", {}, p.path), field("Name", name), h("p.muted.small", {}, "JARVIS can only ever run exactly what's written here, and asks you each time. Leave the program empty if you only want to open this project."), pre ? h("div.note.warn", {}, pre) : null, field("Program", exe, "Full path to Python, Node.js, Java, .NET or a program inside the project"), field("Arguments", args, "One per line"), h("div.two", {}, field("Address to check", ready, "Optional"), field("Seconds to wait", wait)), field("Extra environment variables", env, "Names only, separated by commas"),
    h("div.row.end", {}, h("button.btn", { onclick: closeModal }, "Cancel"), btn("Save project", async () => { await apiPin("projects", { name: name.value, path: p.path, kind: p.kind, profile: exe.value.trim() ? { exe: exe.value.trim(), args: args.value.split("\n").map(x => x.trim()).filter(Boolean), env: env.value.split(",").map(x => x.trim()).filter(Boolean), ready_url: ready.value.trim(), timeout: +wait.value, prerequisites: pre } : null }); closeModal(); render(); }, "main"))], { wide: true });
}

async function addFolder(done = () => { refreshState(); render(); }) {
  let path = "";
  if (S.st.desktop) path = (await api("pick/folder", {})).path;
  else path = await new Promise(ok => { const p = h("input", { placeholder: "C:\\Users\\you\\Documents" }); modal("Approve a folder", [field("Full path", p), h("div.row.end", {}, h("button.btn", { onclick: () => { closeModal(); ok(""); } }, "Cancel"), h("button.btn.main", { onclick: () => ok(p.value.trim()) }, "Continue"))], { sticky: true }); });
  if (path) { await apiPin("folders", { path }); await refreshState(); }
  closeModal(); done();
}
function voiceCheck() {
  const box = h("div.stack", {}, h("p.muted", {}, "Checking…"));
  api("voice").then(v => box.replaceChildren(h("p", {}, v.microphones.length ? `Microphone: ${v.microphones[0]}` : "No microphone was found. You can still type."), h("p", {}, v.installed && v.stt_ready[v.stt_model] ? "Speech recognition is ready, and runs on this computer." : "Speech recognition isn't ready. You can add it on the Voice screen."), h("p", {}, v.can_speak ? "Spoken replies are ready." : "No built-in voice was found, so replies are shown as text."), h("div.row", {}, v.can_speak ? btn("Hear it", () => api("voice/try", {})) : null))).catch(e => box.replaceChildren(h("p.note.bad", {}, e.message)));
  return box;
}

export const pages = {
  async career() {
    const ov = await api("career/overview");
    const p = ov.profile || {}, jobs = ov.jobs || [], contacts = ov.contacts || [], drafts = ov.drafts || [], gmail = ov.gmail || {};
    const q = h("input", { placeholder: "Search jobs (e.g. AI intern, Python, Cybersecurity)" });
    const cat = h("select", {}, [["", "All categories"], ["internship", "Internship"], ["fresher", "Fresher"], ["graduate", "Graduate"], ["software", "Software Engineering"], ["ai_ml", "AI / ML"], ["cybersecurity", "Cybersecurity"], ["remote", "Remote"]].map(([v, l]) => h("option", { value: v }, l)));
    const boardSrc = h("select", {}, [["", "Local + saved"], ["remotive", "Remotive (Remote)"], ["arbeitnow", "Arbeitnow"], ["greenhouse", "Greenhouse (slug)"], ["lever", "Lever (slug)"], ["ashby", "Ashby (slug)"]].map(([v, l]) => h("option", { value: v }, l)));
    const boardSlug = h("input", { placeholder: "Company board slug (for Greenhouse/Lever/Ashby)" });
    const resPath = h("input", { value: p.resume_path || "", placeholder: "Approved resume file path (PDF/DOCX/TXT)" });
    const resName = h("input", { value: p.name || "", placeholder: "Your name" });
    const gAddr = h("input", { value: gmail.address || "", placeholder: "yourname@gmail.com" });
    const gPass = h("input", { type: "password", placeholder: "16-char Gmail App Password" });

    return page("Career Intelligence", "Discover jobs, match your resume, research companies, find public HR contacts, and send PIN-approved cold emails.", null,
      card("1. Job Discovery",
        h("div.two", {}, field("Query", q), field("Category", cat), field("Source", boardSrc), field("Board slug", boardSlug)),
        h("div.row", {}, btn("Discover jobs", async () => {
          const boards = boardSrc.value ? [[boardSrc.value, boardSlug.value.trim()]] : [];
          await api("career/discover", { query: q.value.trim(), category: cat.value, boards });
          toast("Job discovery updated.");
          render();
        }, "main"))),
      card("2. Resume Intelligence",
        h("div.two", {}, field("Your name", resName), field("Resume file path", resPath)),
        h("div.row", {}, btn("Import & Analyze Resume", async () => {
          await api("career/resume", { path: resPath.value.trim(), name: resName.value.trim() });
          toast("Resume analyzed and jobs re-matched.");
          render();
        }, "main")),
        p.skills?.length ? h("p.muted", {}, `Extracted: ${p.skills.join(", ")} (${p.years || 0} yrs)`) : h("p.muted", {}, "No resume imported yet.")),
      card("3. Matching Vacancies & Company Intelligence",
        h("div.list", {}, jobs.length ? jobs.slice(0, 15).map(j => h("div.item", {},
          h("div.grow", {},
            h("div.name", {}, `${j.title} — ${j.company} (${j.location || "Unspecified"})`),
            h("div.path", {}, `${j.fit || "matched"} (${Math.round((j.score || 0) * 100)}%) · ${j.match_reason || ""}`)),
          btn("Company", async () => { const c = await api("career/company", { job_uid: j.uid }); toast(`${c.company}: ${c.hiring_info}`); render(); }, "quiet"),
          btn("Recruiters", async () => { await api("career/recruiters", { job_uid: j.uid }); render(); }, "quiet"),
          btn("3 Drafts", async () => { await api("career/drafts/generate", { job_uid: j.uid }); toast("Generated 3 email drafts."); render(); }, "quiet")))
          : none("No jobs discovered yet. Use Job Discovery above."))),
      card("4. Recruiter Discovery",
        h("div.list", {}, contacts.length ? contacts.slice(0, 12).map(c => h("div.item", {},
          h("div.grow", {}, h("div.name", {}, `${c.name} — ${c.designation} (${c.company})`), h("div.path", {}, `${c.email || "No email"} · ${c.email_status}`)),
          h("span.tag", { class: c.email_status === "posted" || c.email_status === "verified" ? "ok" : "warn" }, c.email_status)))
          : none("No recruiter contacts discovered yet."))),
      card("5. Cold Email Studio & Approval (3 Editable Variants)",
        h("div.list", {}, drafts.length ? drafts.slice(0, 9).map(d => {
          const subj = h("input", { value: d.subject });
          const body = h("textarea", { rows: 4 }, d.body);
          return h("div.card", {},
            h("div.row.between", {}, h("strong", {}, `${d.variant} (${d.status})`), h("span.tag", { class: d.reply_status === "replied" ? "ok" : d.reply_status === "bounced" ? "bad" : "" }, `Reply: ${d.reply_status}`)),
            field("Subject", subj), field("Body", body),
            h("div.row", {},
              btn("Save draft", async () => { await api("career/drafts/save", { id: d.id, subject: subj.value, body: body.value }); toast("Draft saved."); }),
              d.status === "draft" ? btn("Approve & Send (Practice .eml)", async () => { await apiPin("career/drafts/send", { id: d.id, dry_run: true }); toast("Approved & written to outbox."); render(); }, "main") : null,
              btn("Mark Replied", async () => { await api("career/drafts/followup", { id: d.id, reply_status: "replied" }); render(); }, "quiet")));
        }) : none("No email drafts yet. Click '3 Drafts' on a job above."))),
      card("6. Gmail Integration",
        h("div.two", {}, field("Gmail address", gAddr), field("App Password", gPass)),
        h("div.row", {}, btn("Save Gmail Credentials (PIN)", async () => { await apiPin("career/gmail", { address: gAddr.value.trim(), app_password: gPass.value }); gPass.value = ""; toast("Gmail credentials saved."); render(); }))));
  },

  welcome(at = S.st.pin.needs_setup ? 0 : 1) {
    const bar = h("div.steps-bar", { role: "img", "aria-label": `Step ${at + 1} of 5` }, [0, 1, 2, 3, 4].map(i => h("i", { class: i <= at ? "on" : "" })));
    const next = () => pages.welcome(at + 1), end = async () => { await api("setup-done", {}); await refreshState(); closeModal(); };
    const foot = (label = "Next", fn = next) => h("div.row.end", {}, at ? h("button.btn", { onclick: attempt(end) }, "Finish later") : null, h("button.btn.main", { onclick: attempt(fn) }, label));
    const steps = [
      () => ["Choose your PIN", [h("p.muted", {}, "JARVIS asks for it before anything private leaves this computer and before it gets new powers. Only a scrambled hash is stored."), pinForm(next, true)]],
      () => ["Connect Gemini", [h("p.muted", {}, "JARVIS uses Google Gemini to understand and answer you."), privacy(), keyForm(), foot()]],
      () => ["Choose folders", [h("p.muted", {}, "JARVIS can see files only in folders you approve. Documents is a good start."), h("div.row", {}, btn("Approve a folder", () => addFolder(() => pages.welcome(2)), S.st.folders ? "" : "main"), h("span.muted", {}, S.st.folders ? `${S.st.folders} approved` : "None yet")), foot()]],
      () => ["Try your voice", [voiceCheck(), foot()]],
      () => ["You're ready", [h("p.muted", {}, "Try one of these:"), h("ul", {}, ["Explain what a binary search is", "Open Notepad", "Find my latest notes"].map(t => h("li", {}, t))), h("p.muted", {}, "Add apps on the Applications screen first. JARVIS can't delete files or run commands, whoever asks."), foot("Start", end)]],
    ];
    const [t, kids] = steps[Math.min(at, 4)]();
    modal(t, [bar, ...kids], { sticky: true, wide: at === 1 });
    document.getElementById("modal").onkeydown = (k => e => { if (e.key === "Escape") e.preventDefault(); else k(e); })(document.getElementById("modal").onkeydown);
  },

  async history() {
    const { conversations: c } = await api("conversations");
    const q = h("input", { type: "search", placeholder: "Search titles", "aria-label": "Search conversations", oninput: () => draw() }), list = h("div.list");
    const draw = () => { const r = c.filter(x => x.title.toLowerCase().includes(q.value.toLowerCase())); list.replaceChildren(...(r.length ? r.map(x => h("div.item", {}, h("button.grow.btn.quiet", { vars: { "justify-content": "flex-start" }, onclick: attempt(() => openConversation(x.id)) }, h("span.name", { vars: { overflow: "hidden", "text-overflow": "ellipsis" } }, x.title)), h("span.muted.small", {}, when(x.updated)), btn("Forget", () => confirmBox("Forget this conversation?", "JARVIS removes its own record of this chat. Your files aren't touched.", "Forget", async () => { await api(`conversations/${x.id}/forget`, {}); if (S.conv === x.id) { S.conv = null; S.msgs = []; } render(); }), "quiet"))) : [none(c.length ? "No titles match." : "Your conversations will be listed here.")])); };
    draw(); return page("Conversations", "Saved only on this computer.", btn("New conversation", newConversation, "main"), h("section.card.stack", {}, c.length > 5 ? q : null, list));
  },

  async voice() {
    const [v, s] = await Promise.all([api("voice"), api("settings")]);
    const set = k => async e => { try { await save({ [k]: e.target.type === "range" ? +e.target.value : e.target.value }); if (k === "stt_model") render(); } catch (x) { if (!x.silent) toast(x.message); } };
    const get = (name, mb, label) => confirmBox(`Download ${label}?`, `This downloads about ${mb} MB to ${v.models_dir}. It runs on the processor, so it uses no video memory.`, `Download ${mb} MB`, async () => { await api("voice/download", { name }); });
    return page("Voice", "Speech is recognised on this computer. Recordings stay in memory and are dropped after they're written down.", null,
      !v.installed ? h("div.note.warn", {}, "Listening isn't installed. The guide explains how to add it. Typing and spoken replies still work.") : null, v.error ? h("div.note.bad", {}, v.error) : null, v.downloading ? h("div.note", {}, `Downloading ${v.downloading === "wake" ? "the wake word" : v.downloading}. You can keep using JARVIS.`) : null,
      card("Listening", field("Microphone", h("select", { onchange: set("microphone") }, h("option", { value: "" }, "Computer default"), v.microphones.map(m => h("option", { value: m, selected: m === s.microphone }, m)))),
        field("Speech recognition", h("select", { onchange: set("stt_model") }, [["tiny.en", "Fastest, English"], ["base.en", "Balanced, English"], ["small.en", "Most accurate, English"], ["base", "Balanced, many languages"], ["small", "Most accurate, many languages"]].map(([k, t]) => h("option", { value: k, selected: k === s.stt_model }, `${t} (${v.stt_mb[k]} MB)${v.stt_ready[k] ? ", ready" : ""}`)))),
        v.installed && !v.stt_ready[s.stt_model] ? h("div.row", {}, btn("Download this model", () => get(s.stt_model, v.stt_mb[s.stt_model], "speech recognition"), "main")) : null,
        toggle("Let me check what was heard", "Your words appear in the message box before anything is sent. The wake word skips this.", s.review_transcript, on => save({ review_transcript: on })), v.mic_open ? h("div", {}, btn("Turn the microphone off", async () => { await api("voice/microphone-off", {}); render(); })) : null),
      card("Wake word", toggle("Listen for “Hey JARVIS”", "Keeps the microphone open while JARVIS is running. The top bar always shows it.", s.wake_enabled, async on => { if (on && !(v.wake_ready && v.stt_ready[s.stt_model])) throw new Error("Download the wake word and a speech recognition model first."); await save({ wake_enabled: on }); }),
        v.wake_installed && !v.wake_ready ? h("div.row", {}, btn("Download the wake word", () => get("wake", v.wake_mb, "the wake word"), "main")) : null, field("Sensitivity", h("input", { type: "range", min: .2, max: .8, step: .05, value: String(1 - s.wake_threshold), onchange: async e => { try { await save({ wake_threshold: +(1 - e.target.value).toFixed(2) }); } catch (x) { if (!x.silent) toast(x.message); } } }), "Turn it up if JARVIS misses you, and down if it wakes by mistake.")),
      card("Speaking", v.can_speak ? null : h("div.note.warn", {}, "No built-in voices were found, so replies are shown as text."), toggle("Read replies aloud", null, s.speak_replies, on => save({ speak_replies: on })), field("Voice", h("select", { onchange: set("voice") }, h("option", { value: "" }, "Computer default"), v.voices.map(m => h("option", { value: m, selected: m === s.voice }, m)))), field("Speed", h("input", { type: "range", min: -10, max: 10, step: 1, value: String(s.rate), onchange: set("rate") })), h("div.row", {}, btn("Hear it", () => api("voice/try", {})))), card("What the microphone has been doing", h("div.list", {}, v.history.slice(-8).reverse().map(x => h("div.item", {}, h("div.grow", {}, VOICE[x.state]), h("span.muted.small", {}, new Date(x.at * 1000).toLocaleTimeString()))))));
  },

  async model() {
    const [m, s] = await Promise.all([api("model"), api("settings")]); S.model = m;
    const num = (k, o) => h("input", { type: "number", value: String(s[k]), ...o }), f = { max_tokens: num("max_tokens", { min: 64, max: 8192 }), temperature: num("temperature", { min: 0, max: 2, step: .1 }), timeout: num("timeout", { min: 5, max: 300 }) }, out = h("div");
    const names = { ...m.offered }, embNames = { ...(m.offered_embeddings || {}) };
    const pick = (k, label, hint, pool = names) => field(label, h("select", { onchange: async e => { try { await save({ [k]: e.target.value }); await refreshModel(); render(); } catch (x) { if (!x.silent) toast(x.message); } } }, k === "planner_model" ? h("option", { value: "" }, "Same as the main model") : null, Object.entries({ ...pool, ...(s[k] && !pool[s[k]] ? { [s[k]]: s[k] } : {}) }).map(([v, t]) => h("option", { value: v, selected: v === s[k] }, t))), hint);
    const isOllama = m.provider === "Ollama (Local)" || (s.model || "").startsWith("ollama:");
    const word = !m.configured ? "Not set up" : m.status === "connected" ? "Connected" : m.status === "unchecked" ? "Key saved, not checked yet" : "There's a problem";
    const localList = m.local_models || [];
    return page("AI model", isOllama ? "Using local Ollama on this computer (http://127.0.0.1:11434)." : "Google Gemini or local Ollama models on this computer.", null,
      card(null, h("div.row.between", {}, h("div", {}, h("h2", {}, word), h("p.muted", {}, m.message || (m.configured ? `${m.model}, ${isOllama ? "running locally via Ollama" : `key kept in ${m.key_source}`}` : ""))), h("span.tag", { class: m.status === "connected" ? "ok" : "warn" }, m.checked_at ? "Last used " + when(m.checked_at) : "Never used")),
        m.configured ? h("div.row", {}, btn("Check it now", async () => { out.replaceChildren(h("p.muted", {}, isOllama ? "Asking Ollama for a reply…" : "Asking Gemini for a reply…")); await check(out); }, "main"), !isOllama ? btn("Forget the key", async () => { await apiPin("model/key", {}); await refreshModel(); render(); }) : null) : null, out, m.last?.total_ms ? h("p.muted.small", {}, `Last reply: first words after ${m.last.first_token_ms} ms, finished in ${m.last.total_ms} ms.`) : null),
      !isOllama ? card(m.configured ? "Replace the key" : "Add your key", keyForm(render)) : null,
      !isOllama ? card("What goes to Google", privacy()) : null,
      card("Which model", h("div.two", {}, pick("model", "Main model"), pick("planner_model", "Model for understanding requests", "Flash-Lite or a fast local model can feel quicker."), pick("embedding_model", "Embedding model (local)", "Used for local embedding tasks via Ollama.", embNames))),
      card("Replies", h("div.two", {}, field("Longest reply", f.max_tokens, "In tokens"), field("Temperature", f.temperature, "Lower is more predictable."), field("Time limit", f.timeout, "In seconds")), h("div.row", {}, btn("Save", async () => { await save({ max_tokens: parseInt(f.max_tokens.value), timeout: parseInt(f.timeout.value), temperature: +f.temperature.value }); toast("Saved."); }, "main"))),
      card("Models on this computer (Ollama)",
        h("p.muted", {}, localList.length ? `Ollama is running with: ${localList.join(", ")}` : "Ollama local models configured: qwen3.5:4b, phi4-mini, qwen3-embedding:0.6b."),
        h("div.row", {},
          btn("Use qwen3.5:4b", async () => { await save({ model: "ollama:qwen3.5:4b" }); await refreshModel(); render(); }),
          btn("Use phi4-mini", async () => { await save({ model: "ollama:phi4-mini" }); await refreshModel(); render(); }))));
  },

  async apps() {
    const { apps } = await api("apps");
    const edit = a => { const n = h("input", { value: a.name }), al = h("input", { value: (a.aliases || []).join(", ") }), path = h("input", { value: a.path || "", readOnly: !!a.id }), args = h("textarea", { rows: 2, readOnly: !!a.id }, (a.args || []).join("\n")); modal(a.id ? "Edit " + a.name : "Add application", [field("Name", n), field("Other names", al, "Separated by commas, such as browser, chrome"), field("Program file", path), a.id ? null : S.st.desktop ? h("div", {}, btn("Browse", async () => { const p = (await api("pick/program", {})).path; if (p) path.value = p; })) : null, field("Fixed arguments", args, "One per line. Usually empty."), h("div.row.end", {}, h("button.btn", { onclick: closeModal }, "Cancel"), btn("Save", async () => { const body = { name: n.value, path: path.value.trim().replace(/^"|"$/g, ""), aliases: al.value.split(",").map(x => x.trim()).filter(Boolean), args: args.value.split("\n").map(x => x.trim()).filter(Boolean) }; await apiPin(a.id ? `apps/${a.id}/edit` : "apps", body); closeModal(); refreshState(); render(); }, "main"))]); };
    const find = async () => {
      const { found } = await api("apps/discover"); if (!found.length) return toast("No other installed programs were found. Add one by its program file.");
      const sel = new Set(), q = h("input", { type: "search", placeholder: "Search", "aria-label": "Search programs", oninput: () => draw() }), l = h("div.list"), add = btn("Add selected", async () => { const r = await apiPin("apps/batch", { apps: [...sel].map(a => ({ name: a.name, path: a.path })) }); closeModal(); toast(r.failed.length ? `Added ${r.added}. ${r.failed[0].name}: ${r.failed[0].message}` : `Added ${r.added}.`); refreshState(); render(); }, "main");
      const count = () => { add.disabled = !sel.size; add.textContent = sel.size ? `Add ${sel.size} selected` : "Add selected"; };
      const draw = () => l.replaceChildren(...found.filter(a => (a.name + a.path).toLowerCase().includes(q.value.toLowerCase())).slice(0, 80).map(a => h("label.item", {}, h("input", { type: "checkbox", checked: sel.has(a), onchange: e => { e.target.checked ? sel.add(a) : sel.delete(a); count(); } }), h("div.grow", {}, h("div.name", {}, a.name), h("div.path", {}, [a.company, a.path].filter(Boolean).join(", "))))));
      draw(); count(); modal("Installed programs", [q, l, h("div.row.end", {}, h("button.btn", { onclick: closeModal }, "Cancel"), add)], { wide: true });
    };
    return page("Applications", "JARVIS can open only what's on this list, and checks that each program is still the one you added.", [btn("Add by file", () => edit({ name: "" })), btn("Find installed", find, "main")],
      card(null, h("div.list", {}, apps.length ? apps.map(a => h("div.item", {}, icon("app"), h("div.grow", {}, h("div.name", {}, a.name), h("div.path", {}, a.path), a.aliases.length ? h("div.path", {}, "Also: " + a.aliases.join(", ")) : null), a.status !== "verified" ? h("span.tag.warn", {}, a.status === "missing" ? "Missing" : "Changed") : null, a.status === "changed" ? btn("Trust it", async () => { await apiPin(`apps/${a.id}/verify`, {}); render(); }, "quiet") : null, btn("Open", () => ask("Open " + a.name, "OPEN_APPLICATION", { app_id: a.id }), "quiet"), btn("Edit", () => edit(a), "quiet"), btn("Take off list", async () => { await api(`apps/${a.id}/unregister`, {}); refreshState(); render(); }, "quiet"))) : none("No applications yet. “Find installed” lists what's installed on this computer."))));
  },

  async folders() {
    const { folders } = await api("folders");
    return page("Folders", "JARVIS can see files only inside these folders. It skips password files, .git, .venv and similar folders, and it can't delete anything.", btn("Approve a folder", () => addFolder(), "main"),
      ...(folders.length ? folders.map(f => h("section.card.stack", {}, h("div.row.between", {}, h("div.name", { vars: { "overflow-wrap": "anywhere", "font-weight": 600 } }, f.path), f.exists ? null : h("span.tag.warn", {}, "Not found")), toggle("Search inside text files too", "Off means JARVIS looks only at names, dates and sizes when searching.", f.content_ok, on => apiPin(`folders/${f.id}/content`, { on })), h("div", {}, btn("Withdraw access", async () => { await api(`folders/${f.id}/revoke`, {}); refreshState(); render(); })))) : [card(null, none("No folders approved yet. Start with Documents or Downloads."))]));
  },

  async projects() {
    const { projects } = await api("projects");
    const review = async p => { const { profile } = p.profile ? p : await api("projects/suggest", { path: p.path }); profileForm(p, profile); };
    const find = async () => { const { found } = await api("projects/discover"); if (!found.length) return toast("No new projects were found in your approved folders."); modal("Projects found", h("div.list", {}, found.slice(0, 80).map(p => h("div.item", {}, h("div.grow", {}, h("div.name", {}, p.name), h("div.path", {}, p.path)), h("span.tag", {}, p.kind), btn("Review", () => review(p))))), { wide: true }); };
    const log = async p => modal(p.name + " output", h("pre.log", { tabindex: 0 }, (await api(`runs/${p.running.id}/log`)).log || "No output yet."), { wide: true });
    return page("Projects", "Found only inside approved folders. Nothing runs until you've reviewed how.", btn("Find projects", find, "main"),
      card(null, h("div.list", {}, projects.length ? projects.map(p => h("div.item", {}, icon("code"), h("div.grow", {}, h("div.name", {}, p.name), h("div.path", {}, p.path), h("div.path", {}, p.running ? `Running, process ${p.running.pid}` : p.profile ? [p.profile.exe.split(/[\\/]/).pop(), ...p.profile.args.map(a => a.split(/[\\/]/).pop())].join(" ") : "Opens only, no run profile")), btn("Open", () => ask("Open project " + p.name, "OPEN_PROJECT", { project_id: p.id }), "quiet"), p.running ? [btn("Output", () => log(p), "quiet"), btn("Stop", () => ask("Stop " + p.name, "STOP_OWNED_PROCESS", { project_id: p.id }), "quiet")] : p.profile ? btn("Run", () => ask("Run project " + p.name, "RUN_PROJECT", { project_id: p.id }), "quiet") : null, btn("Edit", () => review(p), "quiet"), btn("Take off list", async () => { await api(`projects/${p.id}/unregister`, {}); render(); }, "quiet"))) : none("No projects yet. Approve the folder that holds your code, then choose “Find projects”."))));
  },

  async documents() {
    const { files } = await api("documents/recent"); const sel = new Set(); const cmp = btn("Compare two", async () => { const [a, b] = [...sel]; await ask(`Compare ${a.name} with ${b.name}`, "COMPARE_DOCUMENTS", { path: a.path, path2: b.path }); }); cmp.disabled = true;
    return page("Documents", "PDF, Word, Excel, PowerPoint, CSV, text and Markdown, read on this computer. Macros and links never run.", cmp,
      card(null, h("div.list", {}, files.length ? files.map(f => h("div.item", {}, h("input", { type: "checkbox", "aria-label": "Select " + f.name + " to compare", onchange: e => { e.target.checked ? sel.add(f) : sel.delete(f); cmp.disabled = sel.size !== 2; } }), h("div.grow", {}, h("div.name", {}, f.name), h("div.path", {}, `${f.folder}, ${size(f.size)}, ${when(f.modified)}`)), btn("Read", () => ask("Read " + f.name, "READ_FILE", { path: f.path }), "quiet"), btn("Summarise", () => ask("Summarise " + f.name, "SUMMARIZE_DOCUMENT", { path: f.path }), "quiet"), btn("Ask", () => askDoc(f), "quiet"), btn("Tables", () => ask("Tables in " + f.name, "EXTRACT_TABLES", { path: f.path }), "quiet"))) : [none("Documents from your approved folders will be listed here."), h("div", {}, btn("Choose folders", () => go("folders")))])));
  },

  async research() {
    const { items } = await api("research"), q = h("textarea", { rows: 2, placeholder: "What would you like to find out?", "aria-label": "Question" }), st = h("select", { "aria-label": "Kind of research" }, h("option", { value: "" }, "Choose for me"), Object.entries(S.st.styles).map(([k, s]) => h("option", { value: k }, s.label)));
    const start = async () => { if (q.value.trim()) await ask("Research " + q.value.trim(), "RESEARCH_WEB", { question: q.value.trim(), ...(st.value ? { style: st.value } : {}) }); };
    const show = r => modal(r.question, [h("p.muted.small", {}, when(r.created)), markdown(r.answer), r.notes.length ? h("div.note.warn", {}, r.notes.map(n => h("div", {}, n))) : null, h("div.list", {}, r.sources.map(s => h("div.item", {}, h("span.tag.blue", {}, s.n), h("div.grow", {}, h("div.name", {}, s.title), h("div.path", {}, `${s.domain}, ${s.published || "no date"}`)), link(s.url, "Open")))), h("div.row.end", {}, h("button.btn", { onclick: closeModal }, "Close"))], { wide: true });
    return page("Web research", "Your question goes to a public search engine. Your files, screen and memory never do.", null, card("New research", q, h("div.row", {}, h("div", { vars: { width: "220px" } }, st), btn("Research", start, "main"))),
      card("History", h("div.list", {}, items.length ? items.map(r => h("button.item", { onclick: () => show(r) }, h("div.grow", {}, h("div.name", {}, r.question), h("div.path", {}, `${r.sources.length} sources, ${when(r.created)}`)), h("span.tag", {}, S.st.styles[r.mode]?.label || r.mode))) : none("Your research will be kept here.")), items.length ? h("div", {}, btn("Clear history", () => confirmBox("Clear research history?", "JARVIS removes its own record of past research.", "Clear", async () => { await api("research/clear", {}); render(); }))) : null));
  },

  async security() {
    const s = S.st, d = await api("diagnostics"), names = { pin_ok: "PIN accepted", pin_failed: "Wrong PIN entered", pin_locked: "PIN locked", pin_set: "PIN chosen", pin_changed: "PIN changed", pin_reset: "PIN reset", approval_created: "Asked for your approval", approval_granted: "You approved an action", approval_refused: "You refused an action", approval_expired: "An approval expired", root_added: "Folder approved", root_revoked: "Folder access withdrawn", app_registered: "Application added", app_reverified: "New application version trusted", project_registered: "Project saved", project_started: "Project started", project_stopped: "Project stopped", privileged_change: "Protected setting changed", setting_changed: "Setting changed", provider_key_changed: "Gemini key changed", provider_check: "Gemini checked", model_request: "Asked Gemini", model_ok: "Gemini answered", model_failed: "Gemini failed", transfer_consent: "You agreed to send content", transfer_denied: "Sending was blocked", policy_denied: "A request was refused", file_read: "Document read", file_denied: "File access refused", open_blocked: "File opening refused", launch_requested: "Application start requested", launch_verified: "Application confirmed open", launch_unverified: "Application not confirmed", launch_failed: "Application didn't start" };
    const rule = (t, w, k) => h("div.item", {}, h("div.grow", {}, t), h("span.tag", { class: k }, w));
    const terms = h("textarea", { rows: 3, placeholder: "One per line, such as a project code name" }, s.settings.sensitive_terms.join("\n"));
    return page("Permissions", "These rules are enforced by JARVIS itself. Gemini, documents and web pages can't change them.", null,
      card("What needs your say", h("div.list", {}, rule("Open an application on your list", "Allowed", "ok"), rule("Search and read approved folders", "Allowed", "ok"), rule("Search the public web when you ask", "Allowed", "ok"), rule("Look at a window", "Asks each time", "blue"), rule("Click or type in another window", "Asks each time", "blue"), rule("Send a document, window text or memory to Gemini", "Asks, with PIN", "warn"), rule("Run a project", "Asks, with PIN", "warn"), rule("Add folders, apps or a Gemini key, or trust a changed program", "Needs PIN", "warn"), rule("Turn on Background or Controlled mode", "Needs PIN", "warn"), rule("Run commands, scripts or as administrator", "Never", "bad"), rule("Open password files, .env or .git", "Never", "bad"), rule("Delete files", "Never", "bad"))),
      card("Right now", h("p", {}, `${s.folders} approved folder${s.folders === 1 ? "" : "s"} and ${s.apps} application${s.apps === 1 ? "" : "s"}.`), h("div.row", {}, btn("Folders", () => go("folders")), btn("Applications", () => go("apps")), btn("PIN", () => go("pin")))),
      card("Private words", h("p.muted", {}, "JARVIS removes these from everything before it goes to Gemini or into a log."), terms, h("div.row", {}, btn("Save", async () => { await save({ sensitive_terms: terms.value.split("\n").map(x => x.trim()).filter(Boolean) }); toast("Saved."); }, "main"))),
      card("Security log", h("p.muted.small", {}, d.log_intact ? "No signs of tampering." : "This log was changed outside JARVIS."), h("div.list", {}, d.audit.length ? d.audit.slice(0, 40).map(a => h("div.item", {}, h("div.grow", {}, h("div", {}, names[a.event] || a.event), a.detail && !/^[0-9a-f]{32}$/.test(a.detail) ? h("div.path", {}, a.detail) : null), h("span.muted.small", {}, when(a.created)))) : none("Approvals and changes will be listed here."))));
  },

  async pin() {
    const p = await api("pin");
    return page("PIN", "Needed before anything private leaves this computer and before JARVIS gets new powers. It can never allow file deletion.", null, p.locked_for ? h("div.note.bad", {}, `Locked after too many wrong tries. Try again in ${Math.ceil(p.locked_for / 60)} min.`) : null, p.weak ? h("div.note.warn", {}, "Your PIN is short or simple, so someone at this computer could guess it. Six or more mixed digits is safer.") : null,
      card(p.needs_setup ? "Choose your PIN" : "Change your PIN", pinForm(render, p.needs_setup)), card("How it protects you", h("p.muted", {}, "After 5 wrong tries, PIN entry locks for 5 minutes. Each further lock lasts twice as long, up to a day. Restarting JARVIS doesn't clear it.")),
      card("If you forget it", h("p.muted", {}, "Nobody can recover a PIN. Close JARVIS and run “Reset PIN” from its folder. It also withdraws your folders, apps, project settings and Gemini key. Your files are kept.")));
  },

  async memory() {
    const { items } = await api("memory"), kinds = [["fact", "Fact"], ["preference", "Preference"], ["project", "Project"], ["instruction", "Instruction"]];
    const form = m => { const t = h("textarea", { rows: 3 }, m?.text || ""), k = h("select", {}, kinds.map(([v, l]) => h("option", { value: v, selected: v === m?.kind }, l))); modal(m ? "Edit memory" : "Add a memory", [field("What to remember", t), field("Type", k, "Preferences and instructions are used in every conversation."), h("div.row.end", {}, h("button.btn", { onclick: closeModal }, "Cancel"), btn("Save", async () => { await api(m ? `memory/${m.id}/edit` : "memory", { text: t.value, kind: k.value }); closeModal(); render(); }, "main"))]); };
    return page("Memory", "Only what you ask JARVIS to remember. It never holds passwords or PINs, and never gives permission for anything.", btn("Add", () => form(), "main"),
      card(null, h("div.list", {}, items.length ? items.map(m => h("div.item", {}, h("div.grow", {}, h("div", {}, m.text), h("div.path", {}, `${m.source}, ${when(m.updated)}`)), h("span.tag", {}, kinds.find(k => k[0] === m.kind)[1]), btn("Edit", () => form(m), "quiet"), btn("Forget", async () => { await api(`memory/${m.id}/forget`, {}); render(); }, "quiet"))) : none("Nothing yet. Say “Remember that my exams start in May”.")), items.length ? h("div", {}, btn("Clear all memory", () => confirmBox("Clear all memory?", `JARVIS forgets all ${items.length} saved items. Your files aren't touched.`, "Clear", async () => { await api("memory/clear", {}); render(); }))) : null));
  },

  async activity() {
    const f = pages._f || "", { tasks } = await api("tasks?limit=150&state=" + f);
    const sel = h("select", { "aria-label": "Show", onchange: () => { pages._f = sel.value; render(); } }, [["", "Everything"], ["COMPLETED", "Done"], ["PARTIALLY_COMPLETED", "Partly done"], ["FAILED", "Failed"], ["BLOCKED_BY_POLICY", "Not allowed"], ["CANCELLED", "Stopped"], ["TIMED_OUT", "Timed out"]].map(([v, t]) => h("option", { value: v, selected: v === f }, t)));
    return page("Activity", "Every request and how it ended.", h("div", { vars: { width: "170px" } }, sel), card(null, h("div.list", {}, tasks.length ? tasks.map(taskRow) : none("Nothing here yet."))));
  },

  async openjarvis() {
    const s = await api("openjarvis"), p = h("input", { value: s.path, placeholder: "C:\\Users\\you\\OpenJarvis" }), word = { stopped: "Not running", starting: "Starting", running: "Running", failed: "Didn't start" }[s.phase];
    return page("OpenJarvis", "The original interface this project builds on. It runs separately and isn't changed by JARVIS.", null, s.message ? h("div.note", { class: s.phase === "failed" ? "bad" : "" }, s.message) : null,
      card(null, h("div.row.between", {}, h("div", {}, h("h2", {}, word), h("p.muted", {}, s.url ? s.url : s.configured ? s.path : "Choose the folder where you downloaded OpenJarvis.")), h("span.tag", { class: s.phase === "running" ? "ok" : s.phase === "failed" ? "bad" : "" }, word)), h("div.row", {}, btn(s.url ? "Open it" : "Start and open", openOriginal, "main"), s.owned ? btn("Stop it", async () => { await api("openjarvis/stop", {}); render(); }) : null)),
      s.url && s.api !== "ready" ? h("div.note.warn", {}, "The window is up, but OpenJarvis found no AI model to use. Start LM Studio or Ollama, load a model, then stop and start OpenJarvis here.") : null,
      card("Folder", field("OpenJarvis folder", p, "It contains pyproject.toml, src and frontend."), h("div.row", {}, S.st.desktop ? btn("Browse", async () => { const r = (await api("pick/folder", {})).path; if (r) p.value = r; }) : null, btn("Save", async () => { await save({ openjarvis_path: p.value.trim() }); const n = await api("openjarvis"); toast(n.configured ? "Saved." : "That folder doesn't look like OpenJarvis."); render(); })), !s.uv || !s.node ? h("div.note.warn", {}, `OpenJarvis also needs ${[!s.uv && "uv", !s.node && "Node.js 22 or newer"].filter(Boolean).join(" and ")}. The guide explains how to install ${!s.uv && !s.node ? "them" : "it"}.`) : null));
  },

  async diagnostics() {
    const [d, sys, m, v, oj] = await Promise.all([api("diagnostics"), api("system"), api("model"), api("voice"), api("openjarvis")]);
    const line = (n, ok, t) => h("div.item", {}, h("span.dot", { class: ok ? "ok" : "warn" }), h("div.grow", {}, h("div.name", {}, n), h("div.path", {}, t)));
    return page("Diagnostics", "Live readings. Nothing here changes your computer.", btn("Refresh", render),
      card("System", systemView(sys), h("p.muted.small", {}, `${sys.os}, Python ${sys.python}. JARVIS is using ${size(sys.jarvis_ram)}. Background work: ${d.workers.in_use} running, room for ${d.workers.threads + d.workers.queue}.`)),
      card("Services", h("div.list", {}, line("Gemini", m.status === "connected", m.status === "connected" ? m.model : m.message || "Not checked yet"), line("Speech recognition", v.installed && v.stt_ready[v.stt_model], !v.installed ? "Not installed" : v.stt_ready[v.stt_model] ? v.stt_model + " is ready" : "Model not downloaded"), line("Microphone", v.microphones.length > 0, v.microphones.length ? `${v.microphones.length} found, ${v.mic_open ? VOICE[v.state].toLowerCase() : "not in use"}` : "None found"), line("Spoken replies", v.can_speak, v.can_speak ? `${v.voices.length} voices` : "Not available"), line("Screen features", d.screen, d.screen ? "Available" : "Only on Windows"), line("OpenJarvis", oj.phase === "running", oj.phase === "running" ? oj.url : oj.configured ? "Not running" : "Folder not chosen"))),
      card("Reports", h("div.row", {}, btn("Storage", () => ask("Show what is consuming storage", "STORAGE_ANALYSIS")), btn("Duplicates", () => ask("Find duplicate files", "DUPLICATE_REPORT")))),
      d.last_generation.model ? card("Last reply from the model", h("p", {}, `First word after ${d.last_generation.first_token_ms} ms, finished in ${d.last_generation.total_ms} ms.`)) : null,
      card("Log", h("p.muted.small", {}, d.data_dir), h("pre.log", { tabindex: 0 }, d.log || "Empty")));
  },

  async about() {
    const a = await api("about");
    return page("About", `JARVIS ${a.version}`, null, card(null, h("p", {}, "A personal assistant that runs on your computer. It asks before it acts and before anything private leaves, and it can't delete files."), h("p.muted", {}, "JARVIS is a separate program that works alongside OpenJarvis, which is Apache-2.0 licensed and unmodified."), S.st.desktop ? null : h("div", {}, btn("Quit JARVIS", async () => { await api("quit", {}); document.body.replaceChildren(h("div.page", {}, h("h1", {}, "JARVIS has closed."), h("p.muted", {}, "You can close this tab."))); }))), card("Licences", h("div.list", {}, a.licences.map(l => h("div.item", {}, h("div.grow", {}, h("div.name", {}, l.name), h("div.path", {}, `${l.licence}. ${l.use}`)), link(l.url, "Source"))))));
  },
};
