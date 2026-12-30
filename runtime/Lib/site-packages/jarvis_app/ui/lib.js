// Small helpers. Text from files, pages and models is only ever set as text, never as HTML.
const token = location.hash.slice(1) || sessionStorage.getItem("jarvis-token") || "";
if (location.hash) { sessionStorage.setItem("jarvis-token", token); history.replaceState(null, "", "/"); }

export async function api(path, body) {
  let r;
  try {
    r = await fetch("/api/" + path, { method: body === undefined ? "GET" : "POST", headers: { "X-Jarvis-Token": token, ...(body === undefined ? {} : { "Content-Type": "application/json" }) }, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch { throw Object.assign(new Error("JARVIS isn't running. Close this window and start it again."), { offline: true }); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(data.message || "That didn't work."), { details: data.details || {}, status: r.status, code: data.error });
  return data;
}

export async function listen(onEvent, onState) {
  for (;;) {
    try {
      const r = await fetch("/api/events", { headers: { "X-Jarvis-Token": token } });
      if (!r.ok) throw 0;
      onState(true);
      const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
      let buf = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += value;
        let i;
        while ((i = buf.indexOf("\n\n")) >= 0) { const line = buf.slice(0, i); buf = buf.slice(i + 2); if (line.startsWith("data: ")) onEvent(JSON.parse(line.slice(6))); }
      }
    } catch { /* fall through and reconnect */ }
    onState(false);
    await new Promise(r => setTimeout(r, 1500));
  }
}

export function h(tag, props = {}, ...kids) {
  const [name, ...cls] = tag.split(".");
  const el = document.createElement(name || "div");
  if (cls.length) el.className = cls.join(" ");
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className += " " + v;
    else if (k === "vars") for (const [a, b] of Object.entries(v)) el.style.setProperty(a, b);
    else if (k in el && k !== "list" && typeof v !== "string") el[k] = v;
    else if (k === "value") el.value = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...kids.flat(3).filter(x => x != null && x !== false).map(x => x instanceof Node ? x : String(x)));
  return el;
}

const P = {
  chat: "M4 5h16v11H9l-5 4z", clock: "M12 7v5l3 2M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18", mic: "M12 3a3 3 0 0 0-3 3v5a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3M5 11a7 7 0 0 0 14 0M12 18v3", chip: "M7 7h10v10H7zM10 3v4M14 3v4M10 17v4M14 17v4M3 10h4M3 14h4M17 10h4M17 14h4",
  app: "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z", folder: "M3 6h6l2 2h10v11H3z", code: "M8 8l-4 4 4 4M16 8l4 4-4 4M13.5 5l-3 14", doc: "M6 3h8l4 4v14H6zM14 3v4h4M9 12h6M9 16h6", globe: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18",
  shield: "M12 3l8 3v6c0 5-3.5 8-8 9-4.500-1-8-4-8-9V6z", key: "M8 11a4 4 0 1 0 0 8 4 4 0 0 0 0-8M11 12l8-8M16 7l3 3", book: "M5 4h11a3 3 0 0 1 3 3v13H8a3 3 0 0 1-3-3zM5 17a3 3 0 0 1 3-3h11", list: "M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01", out: "M14 4h6v6M20 4l-9 9M18 14v6H4V6h6",
  pulse: "M3 12h4l3-7 4 14 3-7h4", info: "M12 11v6M12 7.500h.01M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18", send: "M12 19V5M6 11l6-6 6 6", stop: "M7 7h10v10H7z", sound: "M4 10v4h4l5 4V6L8 10zM16 9a4 4 0 0 1 0 6M18.500 6.500a8 8 0 0 1 0 11", mute: "M4 10v4h4l5 4V6L8 10zM17 10l4 4M21 10l-4 4", gear: "M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6M12 3v3M12 18v3M3 12h3M18 12h3M5.600 5.600l2.200 2.200M16.200 16.200l2.200 2.200M18.400 5.600l-2.200 2.200M7.800 16.200l-2.200 2.200",
  plus: "M12 5v14M5 12h14", screen: "M3 5h18v11H3zM9 20h6M12 16v4", search: "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14M16 16l5 5", x: "M6 6l12 12M18 6L6 18", panel: "M4 5h16v14H4zM14 5v14",
};
export function icon(name) {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("class", "i"); s.setAttribute("aria-hidden", "true");
  const p = document.createElementNS("http://www.w3.org/2000/svg", "path"); p.setAttribute("d", P[name]); s.append(p);
  return s;
}

export const size = n => { for (const u of ["bytes", "KB", "MB", "GB"]) { if (n < 1024 || u === "GB") return (u === "bytes" || u === "KB" ? Math.round(n) : n.toFixed(1)) + " " + u; n /= 1024; } };
export const when = t => { const d = new Date(t * 1000), now = new Date(); const time = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }); return d.toDateString() === now.toDateString() ? time : d.toLocaleDateString([], { day: "numeric", month: "short", ...(d.getFullYear() !== now.getFullYear() ? { year: "numeric" } : {}) }) + ", " + time; };

function inline(text, onCite) {
  const out = []; let last = 0;
  for (const m of text.matchAll(/`([^`]+)`|\*\*([^*]+)\*\*|\[(\d+(?:\s*,\s*\d+)*)\]/g)) {
    if (m[3] && !onCite) continue;
    out.push(text.slice(last, m.index)); last = m.index + m[0].length;
    if (m[1]) out.push(h("code", {}, m[1])); else if (m[2]) out.push(h("strong", {}, m[2]));
    else for (const n of m[3].split(",")) out.push(h("button.cite", { type: "button", "aria-label": "Source " + n.trim(), onclick: () => onCite(+n) }, n.trim()));
  }
  out.push(text.slice(last)); return out;
}
export function markdown(text, onCite) {
  const box = h("div.md"), lines = text.split("\n");
  let list = null, para = [];
  const flush = () => { if (para.length) box.append(h("p", {}, inline(para.join(" "), onCite))); para = []; list = null; };
  for (let i = 0; i < lines.length; i++) {
    const l = lines[i];
    if (l.trim().startsWith("```")) { flush(); const code = []; while (++i < lines.length && !lines[i].trim().startsWith("```")) code.push(lines[i]); box.append(h("pre", {}, h("code", {}, code.join("\n")))); continue; }
    const b = l.match(/^\s*(?:[-*•]|(\d+)[.)])\s+(.*)/);
    if (b) { const kind = b[1] ? "ol" : "ul"; if (!list || list.localName !== kind) { flush(); list = h(kind, b[1] ? { start: +b[1] } : {}); box.append(list); } list.append(h("li", {}, inline(b[2], onCite))); continue; }
    const hd = l.match(/^#{1,6}\s+(.*)/);
    if (hd) { flush(); box.append(h("h3", {}, inline(hd[1], onCite))); continue; }
    if (!l.trim()) { flush(); continue; }
    list = null; para.push(l.trim());
  }
  flush(); return box;
}

export function toast(text) { const t = h("div.toast", {}, text); document.getElementById("toasts").append(t); setTimeout(() => t.remove(), 5500); }
export const attempt = fn => async e => { const b = e?.currentTarget; if (b?.disabled !== undefined) b.disabled = true; try { return await fn(e); } catch (x) { if (!x.silent) toast(x.message); } finally { if (b?.disabled !== undefined) b.disabled = false; } };

let restore = null;
export function closeModal() { const m = document.getElementById("modal"); if (m.hidden) return; m.hidden = true; m.replaceChildren(); m.onkeydown = m.onclick = null; document.getElementById("app").inert = false; restore?.focus?.(); }
export function modal(title, kids, { wide, onclose, sticky } = {}) {
  const m = document.getElementById("modal"); if (m.hidden) restore = document.activeElement;
  const s = h("div.sheet" + (wide ? ".wide" : ""), { role: "dialog", "aria-modal": "true", "aria-label": title }, h("h2", {}, title), kids);
  m.replaceChildren(s); m.hidden = false; document.getElementById("app").inert = true;
  const quit = () => { closeModal(); onclose?.(); };
  m.onclick = e => { if (e.target === m && !sticky) quit(); };
  m.onkeydown = e => {
    if (e.key === "Escape") { e.preventDefault(); quit(); }
    if (e.key === "Tab") { const f = [...s.querySelectorAll("button,input,select,textarea,a[href],summary")].filter(x => !x.disabled); const a = f[0], z = f.at(-1); if (e.shiftKey && document.activeElement === a) { e.preventDefault(); z.focus(); } else if (!e.shiftKey && document.activeElement === z) { e.preventDefault(); a.focus(); } }
  };
  (s.querySelector("input,select,textarea") || s.querySelector(".btn"))?.focus();
  return s;
}
export const confirmBox = (title, text, action, fn) => modal(title, [h("p.muted", {}, text), h("div.row.end", {}, h("button.btn", { onclick: closeModal }, "Cancel"), h("button.btn.main", { onclick: attempt(async () => { await fn(); closeModal(); }) }, action))]);

// Privileged changes: the backend refuses without a PIN and says what it is for. Ask, then send the same change again.
// The PIN lives only in the box and in this one request.
export async function apiPin(path, body = {}) {
  try { return await api(path, body); }
  catch (e) {
    if (e.details?.needs_setup) { toast(e.message); throw Object.assign(e, { silent: true }); }
    if (!e.details?.needs_pin) throw e;
    return askPin(e.details.action, e.details.shown, pin => api(path, { ...body, pin }));
  }
}
function askPin(title, shown, send) {
  return new Promise((done, fail) => {
    const m = document.getElementById("modal"), was = m.hidden ? null : { kids: [...m.childNodes], click: m.onclick, key: m.onkeydown };
    const back = () => { if (was) { m.replaceChildren(...was.kids); m.onclick = was.click; m.onkeydown = was.key; } else closeModal(); };
    const pin = h("input.pin", { type: "password", inputmode: "numeric", maxlength: 12, autocomplete: "off", "aria-label": "Your PIN" }), err = h("p.note.bad", { hidden: true, role: "alert" });
    const cancel = () => { pin.value = ""; back(); fail(Object.assign(new Error("Cancelled"), { silent: true })); };
    const ok = async () => { const v = pin.value; pin.value = ""; try { const r = await send(v); back(); done(r); } catch (x) { if (/AUTH_PIN/.test(x.code || "")) { err.textContent = x.message; err.hidden = false; pin.focus(); } else { back(); fail(x); } } };
    pin.onkeydown = e => { if (e.key === "Enter") ok(); };
    modal(title, [h("dl.facts", {}, shown.map(d => [h("dt", {}, d.label), h("dd", {}, d.value)])), h("label.field", {}, h("span", {}, "PIN"), pin), err, h("div.row.end", {}, h("button.btn", { onclick: cancel }, "Cancel"), h("button.btn.main", { onclick: ok }, "Confirm"))], { sticky: true });
    m.onkeydown = (k => e => { if (e.key === "Escape") { e.preventDefault(); cancel(); } else k(e); })(m.onkeydown);
  });
}
