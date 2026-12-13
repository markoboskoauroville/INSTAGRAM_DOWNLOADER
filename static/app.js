// The page. Every call goes through api(), which always sends the guard header (GET included).
// It talks to the same /api the Mantra Door and instagram_client.py use.
"use strict";
const GUARD = document.body.dataset.guard;
const $ = (id) => document.getElementById(id);
let BOOT = null;            // /health's boot time: when it changes, the server restarted (an update)
let UPDATE_OFFERED = false;
let LOG_ID = null;
let LAST_JOBS = "";

async function api(path, body) {
  const opts = { headers: { [GUARD]: "1" } };
  if (body !== undefined) {
    opts.method = "POST";
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const r = await fetch(path, opts);
  let j = {};
  try { j = await r.json(); } catch (e) { j = { ok: false, error: "the server answered " + r.status }; }
  return j;
}

function say(text, err) {
  const m = $("msg");
  m.textContent = text || " ";
  m.classList.toggle("err", !!err);
}

function usable(el, yes) { el.classList.toggle("off", !yes); }   // dim, never hide

async function act(name, args) {
  const j = await api("/api/" + name, args || {});
  if (!j.ok) say(j.error || "that did not work", true);
  return j;
}

function links() {
  return $("links").value.split(/[\s,]+/).map((s) => s.trim()).filter(Boolean);
}

function countLinks() {
  const n = links().length;
  $("count").textContent = n ? `${n} link${n > 1 ? "s" : ""}` : "no links yet";
  usable($("go"), n > 0);
  $("go").classList.toggle("lit", n > 0);
}

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

function button(label, onClick) {
  const b = el("button", "btn small", label);
  b.addEventListener("click", onClick);
  return b;
}

const STATE_WORD = { queued: "queued", login: "waiting for login", downloading: "downloading",
                     done: "done", failed: "failed", cancelled: "cancelled" };
const SITE_NAME = { instagram: "Instagram", facebook: "Facebook", youtube: "YouTube" };

function jobCard(j) {
  const c = el("div", "job " + j.state);
  const top = el("div", "top");
  top.append(el("span", "num", "#" + j.id),
             el("span", "site", j.kind === "login" ? "Login · " + (SITE_NAME[j.site] || j.site)
                                                  : (SITE_NAME[j.site] || j.site)),
             el("span", "state", STATE_WORD[j.state] + (j.state === "downloading" && j.percent
                                                        ? " " + Math.round(j.percent) + "%" : "")));
  c.append(top);
  c.append(el("div", "url", j.link && j.link !== j.url ? `${j.link}  →  ${j.url}` : j.url));
  const bar = el("div", "bar"); const fill = el("div");
  fill.style.width = (j.state === "done" ? 100 : (j.percent || 0)) + "%";
  bar.append(fill); c.append(bar);
  c.append(el("div", "note", j.message || (j.engine && j.state === "downloading" ? "with " + j.engine : " ")));
  const files = el("div", "files");
  (j.names || []).forEach((name, n) => {
    const a = el("a", "", name);
    a.href = `/file/${j.id}/${n}`; a.target = "_blank"; a.rel = "noopener";
    files.append(a);
  });
  c.append(files);
  const acts = el("div", "acts");
  const active = ["queued", "login", "downloading"].includes(j.state);
  const show = button("Show", () => act("reveal", { id: j.id }));
  usable(show, (j.names || []).length > 0);
  const again = active ? button("Cancel", () => act("cancel", { id: j.id }))
                       : button("Retry", async () => { const r = await act("retry", { id: j.id }); if (r.ok) say("queued again"); });
  acts.append(show, button("Log", () => showLog(j.id)), again,
              button("Remove", () => act("remove", { id: j.id })));
  c.append(acts);
  return c;
}

async function showLog(id) {
  LOG_ID = id;
  const r = await act("log", { id });
  if (!r.ok) return;
  const pre = $("log");
  pre.classList.remove("dim");
  pre.textContent = `#${id}\n` + (r.result.log.join("\n") || "(nothing yet)");
  pre.scrollTop = pre.scrollHeight;
}

function draw(s) {
  // Logins
  document.querySelectorAll(".login").forEach((row) => {
    const site = row.dataset.site;
    const on = !!(s.sessions || {})[site];
    row.classList.toggle("on", on);
    row.querySelector(".st").textContent = on ? "logged in"
      : (site === "youtube" ? "not logged in (most videos work without)" : "not logged in");
    const b = row.querySelector("button");
    b.textContent = on ? "Log in again" : "Log in";
    b.classList.toggle("lit", !on && site !== "youtube");
  });
  const br = s.browser || {};
  const mac = br.kind === "gi-browser";
  usable($("browser"), mac && br.installed);
  $("browserLine").textContent = !mac ? "Termux: logins happen in Firefox for Android, over adb"
    : br.installed ? (br.running ? "GI Browser is open" : "GI Browser keeps your logins")
    : "GI Browser is not installed yet: run the installer again";

  // Downloads
  const sig = JSON.stringify(s.jobs.map((j) => [j.id, j.state, Math.round(j.percent), j.message, (j.names || []).length, j.engine]));
  if (sig !== LAST_JOBS) {
    LAST_JOBS = sig;
    const box = $("jobs");
    box.replaceChildren();
    if (!s.jobs.length) box.append(el("div", "empty dim", "No downloads yet. Paste a link above."));
    s.jobs.forEach((j) => box.append(jobCard(j)));
  }
  const finished = s.jobs.filter((j) => !["queued", "login", "downloading"].includes(j.state)).length;
  usable($("clear"), finished > 0);
  $("qline").textContent = s.running ? `#${s.running} running · ${s.queued} queued` : (s.queued ? `${s.queued} queued` : " ");
  if (LOG_ID !== null && s.running === LOG_ID) showLog(LOG_ID);
}

async function poll() {
  let next = document.hidden ? 5000 : 1000;
  try {
    const h = await api("/health");
    $("link").classList.remove("lost");
    if (BOOT === null) BOOT = h.boot;
    else if (h.boot !== BOOT) { location.reload(); return; }   // restarted after an update
    draw(await api("/api/state"));
  } catch (e) {
    $("link").classList.add("lost");
    next = 1000;
  }
  setTimeout(poll, next);
}

$("links").addEventListener("input", countLinks);
$("links").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); $("go").click(); }
});
$("paste").addEventListener("click", async () => {
  try {
    const t = await navigator.clipboard.readText();
    if (t) {
      const v = $("links").value.trim();
      $("links").value = (v ? v + "\n" : "") + t.trim();
      countLinks();
    }
  } catch (e) { say("the browser did not allow reading the clipboard: paste with ⌘V", true); }
});
$("go").addEventListener("click", async () => {
  const urls = links();
  if (!urls.length) return;
  const j = await act("download", { urls });
  if (!j.ok) return;
  const r = j.result;
  $("links").value = r.rejected.map((x) => x.link).join("\n");
  countLinks();
  say(`${r.jobs.length} queued` + (r.rejected.length ? ` · ${r.rejected.length} not understood (left in the box): ${r.rejected[0].error}` : ""),
      r.rejected.length > 0);
});
document.querySelectorAll(".login").forEach((row) => {
  row.querySelector("button").addEventListener("click", async () => {
    const r = await act("login", { site: row.dataset.site });
    if (r.ok) say(r.result.opened ? `log in in GI Browser; the lamp turns green by itself`
                                  : `getting the cookie from Firefox (download #${r.result.job})`);
  });
});
$("browser").addEventListener("click", () => act("browser"));
$("clear").addEventListener("click", () => act("clear"));

$("check").addEventListener("click", async () => {
  $("updLine").textContent = "checking…";
  const j = await act("check-update");
  if (!j.ok) { $("updLine").textContent = " "; return; }
  const r = j.result;
  UPDATE_OFFERED = !r.up_to_date;
  $("updLine").textContent = r.up_to_date ? `v${r.installed} is the latest`
                                          : `v${r.installed} installed → v${r.latest} available`;
  usable($("update"), UPDATE_OFFERED);
  $("update").classList.toggle("lit", UPDATE_OFFERED);
});
$("update").addEventListener("click", async () => {
  if (!UPDATE_OFFERED) return;
  usable($("update"), false);
  $("updLine").textContent = "updating…";
  const j = await act("update");
  if (j.ok) $("updLine").textContent = "updated, restarting… the page reloads by itself";
});

countLinks();
poll();
