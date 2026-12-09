// Helpers shared by every page.
"use strict";

/* ---- languages -----------------------------------------------------------------
   Every text of the site is written in English. t("Send Request") gives it in the
   language the visitor chose; the translations are in public/lang/ru.js and
   public/lang/kk.js, and a text without a translation simply stays English. Texts with
   numbers or names use {placeholders}: t("Sending as {name}", { name }). The static
   texts of the HTML files are translated the same way when the page opens. */
const LANGUAGES = { en: "English", ru: "Русский", kk: "Қазақша" };
const LANGUAGE_KEY = "language";
const LANG = interfaceLanguage();
const LOCALE = { en: "en-GB", ru: "ru-RU", kk: "kk-KZ" }[LANG];
const DICTIONARY = (window.TRANSLATIONS || {})[LANG] || {};

// The language from the address (?lang=ru, for this page only), else the usual one.
function interfaceLanguage() {
  const fromAddress = new URLSearchParams(window.location.search).get("lang");
  const usual = usualLanguage();
  if (!document.cookie.split("; ").includes(`lang=${usual}`)) rememberLanguage(usual);
  return LANGUAGES[fromAddress] ? fromAddress : usual;
}

// The language chosen in the menu before, else the browser's.
function usualLanguage() {
  try {
    const saved = window.localStorage.getItem(LANGUAGE_KEY);
    if (LANGUAGES[saved]) return saved;
  } catch {
    /* storage is switched off */
  }
  for (const code of navigator.languages || [navigator.language || "en"]) {
    const short = String(code).slice(0, 2).toLowerCase();
    if (LANGUAGES[short]) return short;
  }
  return "en";
}

// The usual language is kept in a cookie too: the server then sends every page with the
// dictionary of that language only (app/main.py), a third of the weight of a page with both.
function rememberLanguage(code) {
  document.cookie = `lang=${code}; path=/; max-age=31536000; samesite=lax`;
}

function fill(template, params) {
  return template.replace(/\{(\w+)\}/g, (all, name) => (params && name in params ? String(params[name]) : all));
}

function t(text, params) {
  const translated = (DICTIONARY.texts || {})[text];
  return fill(typeof translated === "string" ? translated : text, params);
}

// A text with a number: tn("{n} request", "{n} requests", 5). Russian has three forms
// (1 заявка, 2 заявки, 5 заявок): the dictionary keeps them as {one, few, many} under the
// English plural text. Kazakh uses one form after a number.
function tn(one, other, n, params) {
  const values = { n: formatNumber(n), ...params };
  const forms = (DICTIONARY.texts || {})[other];
  if (!forms) return fill(n === 1 ? one : other, values);
  if (typeof forms === "string") return fill(forms, values);
  const form = new Intl.PluralRules(LOCALE).select(n);
  return fill(forms[form] || forms.many || forms.other, values);
}

// Names that come from the server in English. Departments renamed by an admin keep their name.
function nameOf(kind, value) {
  return nameIn(LANG, kind, value);
}

// The same in another language, e.g. the department name inside a Kazakh reply template.
function nameIn(language, kind, value) {
  const names = ((window.TRANSLATIONS || {})[language] || {}).names || {};
  return (names[kind] || {})[value] || value;
}
const statusName = (value) => nameOf("status", value);
const priorityName = (value) => nameOf("priority", value);
const categoryName = (value) => nameOf("category", value);
const departmentName = (value) => nameOf("department", value);
const workflowName = (value) => nameOf("workflow", value);
const languageName = (value) => nameOf("language", value);
const signalName = (value) => nameOf("signal", value);          // why the AI raised the priority

/* ---- building HTML safely -------------------------------------------------
   h("div", {class: "card"}, "text", otherElement) creates elements with
   textContent, never innerHTML, so text typed by a student can not turn into
   HTML or scripts. */
function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  setAttributes(el, attrs);
  appendChildren(el, children);
  return el;
}

function svg(tag, attrs, ...children) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  setAttributes(el, attrs);
  appendChildren(el, children);
  return el;
}

function setAttributes(el, attrs) {
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") el.setAttribute("class", value);
    else if (key === "style") Object.assign(el.style, value);
    else if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else el.setAttribute(key, value === true ? "" : value);
  }
}

function appendChildren(el, children) {
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    el.append(child.nodeType ? child : document.createTextNode(String(child)));
  }
}

const $ = (selector) => document.querySelector(selector);

/* ---- talking to the server ------------------------------------------------ */
async function api(path, options = {}) {
  // X-Language: the server writes its messages, the request history and emails in this language
  const init = { method: options.method || "GET", headers: { "X-Language": LANG }, credentials: "same-origin" };
  if (options.file !== undefined) {
    // a file goes as it is; its name in a header, encoded: a header holds only Latin letters
    init.headers["Content-Type"] = "application/octet-stream";
    init.headers["X-File-Name"] = encodeURIComponent(options.file.name);
    init.body = options.file;
  } else if (options.body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(options.body);
  }
  let response;
  try {
    response = await fetch(path, init);
  } catch {
    throw new Error(t("Could not reach the server. Please check that it is running."));
  }
  let data = null;
  try {
    data = await response.json();
  } catch {
    /* the answer was not JSON */
  }
  if (!response.ok) {
    const error = new Error((data && data.error) || t("Something went wrong ({status}).", { status: response.status }));
    error.status = response.status;
    error.field = data && data.field;      // the form field the problem is about, when known
    error.code = data && data.code;        // a problem the page handles in its own way, e.g. "unclear_text"
    throw error;
  }
  return data;
}

/* ---- news on a page that stays open ---------------------------------------- */
// A conversation shows the answer of the other side within a few seconds: while it is open and
// somebody uses the page, the page asks for news every QUICK_SECONDS. After IDLE_MINUTES without a
// click or a key it asks every SLOW_SECONDS, as all open pages do. A hidden tab asks nothing and
// asks at once when it is shown again or its window comes to the front. Each question is one small
// request: the free plans of Vercel and Turso count them.
const QUICK_SECONDS = 3;
const SLOW_SECONDS = 20;
const IDLE_MINUTES = 10;
let lastUse = Date.now();

const idle = () => Date.now() - lastUse > IDLE_MINUTES * 60 * 1000;

// check(): asks the server and shows what is new. quick(): is a conversation open now?
// Returns a function to call when quick() changed: the next question comes at the new pace.
function keepFresh(check, quick) {
  let timer = null;
  let asking = false;
  function wait() {
    clearTimeout(timer);
    if (asking || document.hidden) return;       // the question being asked sets the next one
    timer = setTimeout(ask, (quick() && !idle() ? QUICK_SECONDS : SLOW_SECONDS) * 1000);
  }
  async function ask() {
    clearTimeout(timer);
    if (asking || document.hidden) return;       // asking now, or nobody sees the page
    asking = true;
    try {
      await check();
    } catch {
      /* the next question will try again */
    }
    asking = false;
    wait();
  }
  document.addEventListener("visibilitychange", ask);
  window.addEventListener("focus", ask);
  for (const type of ["pointerdown", "keydown"]) {
    document.addEventListener(type, () => {
      const wasIdle = idle();
      lastUse = Date.now();
      if (wasIdle) ask();                        // back after a break: news at once
    }, true);
  }
  wait();
  return wait;
}

// New messages appear above the answer being written: the field (and the text the person is
// typing) stays at the same place on the screen.
function keepInPlace(change) {
  const field = document.activeElement !== document.body ? document.activeElement : null;
  const before = field ? field.getBoundingClientRect().top : 0;
  change();
  if (field && field.isConnected) window.scrollBy(0, field.getBoundingClientRect().top - before);
}

/* ---- formatting ----------------------------------------------------------- */
// Some browsers know no Kazakh dates and numbers: they write "M10 23" and "1,234.5". So the
// Kazakh months are written out here, and numbers are written like in Russian: 1 234,5.
const KAZAKH_MONTHS = ["қаң.", "ақп.", "нау.", "сәу.", "мам.", "мау.", "шіл.", "там.", "қыр.", "қаз.", "қар.", "жел."];
const NUMBER_LOCALE = LANG === "kk" ? "ru-RU" : LOCALE;

function dayAndMonth(date) {
  if (LANG === "kk") return `${date.getDate()} ${KAZAKH_MONTHS[date.getMonth()]}`;
  return date.toLocaleDateString(LOCALE, { day: "numeric", month: "short" });
}

function formatDateTime(iso) {
  const date = new Date(iso);
  if (LANG === "kk") return `${dayAndMonth(date)}, ${date.toLocaleTimeString(NUMBER_LOCALE, { hour: "2-digit", minute: "2-digit" })}`;
  return date.toLocaleString(LOCALE, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

function formatDay(isoDate) {
  return dayAndMonth(new Date(isoDate + "T00:00:00"));
}

function formatDuration(hours) {
  if (hours === null || hours === undefined) return "–";
  const abs = Math.abs(hours);
  if (abs < 1) return t("{n} min", { n: formatNumber(Math.max(1, Math.round(abs * 60))) });
  if (abs < 10) return t("{n} h", { n: formatNumber(Math.round(abs * 10) / 10) });
  if (abs < 48) return t("{n} h", { n: formatNumber(Math.round(abs)) });
  return t("{n} d", { n: formatNumber(Math.round(abs / 24 * 10) / 10) });
}

function timeAgo(iso) {
  const hours = (Date.now() - new Date(iso).getTime()) / 3600000;
  if (hours < 1 / 60) return t("just now");
  if (hours < 1) return t("{n} min ago", { n: Math.round(hours * 60) });
  if (hours < 24) return t("{n} h ago", { n: Math.round(hours) });
  return t("{n} d ago", { n: Math.round(hours / 24) });
}

function percent(share) {
  return share === null || share === undefined ? "–" : `${Math.round(share * 100)}%`;
}

function formatNumber(value, options) {
  return value === null || value === undefined ? "–" : Number(value).toLocaleString(NUMBER_LOCALE, options);
}

/* ---- small UI pieces ------------------------------------------------------ */
function chip(text, kind) {
  return h("span", { class: `chip ${kind || ""}`.trim() }, text);
}

function priorityChip(priority) {
  return chip(priorityName(priority), `dot chip-${priority.toLowerCase()}`);
}

function statusChip(status) {
  return chip(statusName(status), `chip-${status.toLowerCase().replaceAll(" ", "-")}`);
}

// A rating from 1 to 5 as stars, always with the number next to them.
function stars(rating) {
  return h("span", { class: "stars", role: "img", "aria-label": t("{rating} of 5", { rating }) },
    "★".repeat(rating) + "☆".repeat(5 - rating));
}

// One message of a conversation. `mine` puts it on the right side.
function messageBubble(message, mine) {
  const kind = message.internal ? "note" : (mine ? "mine" : "theirs");
  return h("li", { class: `bubble bubble-${kind}` },
    h("div", { class: "bubble-head" },
      message.internal ? t("{name} · internal note", { name: message.name }) : message.name,
      h("time", { datetime: message.at }, formatDateTime(message.at))),
    h("div", { class: "bubble-body" }, message.file ? fileLink(message.file) : message.body));
}

/* ---- working time: the deadline clock runs only then (app/workflow.py) ------------------ */
// 0 = Monday, as WORKING_DAYS in app/config.py
function weekdayName(day) {
  return [t("Monday"), t("Tuesday"), t("Wednesday"), t("Thursday"), t("Friday"), t("Saturday"), t("Sunday")][day];
}

// "Saturday, Sunday and public holidays"
function wordList(words) {
  if (words.length < 2) return words.join("");
  return t("{list} and {last}", { list: words.slice(0, -1).join(", "), last: words[words.length - 1] });
}

// "Not counted: Saturday and Sunday." ("" when every day counts)
function daysOffText(daysOff, holidays) {
  const words = [...(daysOff || []).map(weekdayName), ...(holidays ? [t("public holidays")] : [])];
  return words.length ? t("Not counted: {days}.", { days: wordList(words) }) : "";
}

// 9 -> "9:00", 8.5 -> "8:30"
function clockText(hours) {
  const minutes = Math.round(hours * 60);
  return `${Math.floor(minutes / 60)}:${String(minutes % 60).padStart(2, "0")}`;
}

// No working hours (WORK_HOURS=00:00-24:00): every hour of a working day counts
const wholeDays = (workHours) => !workHours || (workHours[0] <= 0 && workHours[1] >= 24);

// "Only working time counts: 9:00–18:00. Not counted: Saturday and Sunday."
function workTimeText(workHours, daysOff, holidays) {
  const hours = wholeDays(workHours) ? ""
    : t("Only working time counts: {from}–{to}.", { from: clockText(workHours[0]), to: clockText(workHours[1]) });
  return [hours, daysOffText(daysOff, holidays)].filter(Boolean).join(" ");
}

// The time to answer of a priority: "1 working day", "3 working days", "4 working hours"
function slaText(hours, workHours) {
  const day = wholeDays(workHours) ? 24 : workHours[1] - workHours[0];
  const days = hours / day;
  if (hours >= day && Math.abs(days - Math.round(days)) < 1e-6) {
    return tn("{n} working day", "{n} working days", Math.round(days));
  }
  return tn("{n} working hour", "{n} working hours", hours);
}

// Next to the deadline of a request: why the date is later than the hours alone would give.
// With working hours that is always so; with whole days only when the time crosses a day off.
function deadlineNote(request) {
  if (!wholeDays(request.workHours)) return workTimeText(request.workHours, request.daysOff, request.holidays);
  const off = request.daysOff || [];
  const end = new Date(request.dueAt);
  for (const day = new Date(request.createdAt); day < end; day.setDate(day.getDate() + 1)) {
    if (off.includes((day.getDay() + 6) % 7)) return daysOffText(off, request.holidays);
  }
  return "";
}

/* ---- files in a conversation (app/attachments.py) -------------------------------------- */
const FILE_TYPES = ["image/png", "image/jpeg", "application/pdf"];

function formatSize(bytes) {
  if (bytes < 1024 * 1024) return t("{n} KB", { n: formatNumber(Math.max(1, Math.round(bytes / 1024))) });
  return t("{n} MB", { n: formatNumber(Math.round((bytes / 1024 / 1024) * 10) / 10) });
}

// A picture shows small, a PDF as a link; both open in a new tab. The address checks who asks.
function fileLink(file) {
  const picture = file.type.startsWith("image/");
  return h("a", { class: "file-link", href: file.url, target: "_blank", rel: "noopener" },
    picture ? h("img", { class: "file-thumb", src: file.url, alt: "" }) : h("span", { class: "file-icon", "aria-hidden": "true" }, "PDF"),
    h("span", { class: "file-text" }, h("span", { class: "file-name" }, file.name),
      h("span", { class: "file-size" }, formatSize(file.size))));
}

// Said at once, before the upload; the server checks the same again.
function fileProblem(file, maxMb) {
  if (!FILE_TYPES.includes(file.type)) return t("{name}: only PNG, JPG and PDF files can be attached.", { name: file.name });
  if (file.size > maxMb * 1024 * 1024) return t("{name} is larger than {mb} MB.", { name: file.name, mb: maxMb });
  return "";
}

/* "Attach a file": the chosen files are kept in `files`, an array the page owns, so they stay
   when the page redraws. The real file input stays in the page (hidden from the eye only) for
   the keyboard and screen readers; the label in front of it looks like a button. */
function filePicker(id, files, maxMb, onChange = () => {}) {
  const input = h("input", { type: "file", id, class: "visually-hidden", multiple: true, accept: FILE_TYPES.join(",") });
  const chosen = h("ul", { class: "file-chosen" });
  const problem = h("p", { class: "field-error", role: "alert" });
  const draw = () => {
    chosen.replaceChildren(...files.map((file, index) => h("li", {},
      h("span", {}, `${file.name} · ${formatSize(file.size)}`),
      h("button", { class: "file-remove", type: "button", "aria-label": t("Remove {name}", { name: file.name }),
        onclick: () => { files.splice(index, 1); draw(); onChange(); } }, "×"))));
    chosen.hidden = !files.length;
  };
  input.addEventListener("change", () => {
    const problems = [];
    [...input.files].forEach((file) => {
      const reason = fileProblem(file, maxMb);
      if (reason) problems.push(reason);
      else files.push(file);
    });
    input.value = "";
    problem.textContent = problems.join(" ");
    draw();
    onChange();
  });
  draw();
  return h("div", { class: "file-picker" },
    h("div", { class: "file-row" }, input,
      h("label", { for: id, class: "btn btn-quiet btn-small file-button" }, t("Attach a file")),
      h("span", { class: "file-hint" }, t("PNG, JPG or PDF, up to {mb} MB", { mb: maxMb }))),
    chosen, problem);
}

/* Sends the files one by one and takes each sent one out of `files` (a retry does not send it
   twice). Returns the last answer of the server, or null when there was nothing to send.
   quiet: the same answer already had a text, so the other side gets no extra email; of
   several files only the first one may send an email. `extra` adds to the address. */
async function uploadFiles(path, files, quiet, extra = {}) {
  let result = null;
  while (files.length) {
    const params = new URLSearchParams({ ...extra, quiet: quiet || result ? "1" : "0" });
    result = await api(`${path}?${params}`, { method: "POST", file: files[0] });
    files.shift();
  }
  return result;
}

function tile(label, value, note, attention) {
  return h("div", { class: `tile ${attention ? "attention" : ""}`.trim() },
    h("div", { class: "tile-label" }, label),
    h("div", { class: "tile-value" }, value),
    note ? h("div", { class: "tile-note" }, note) : null);
}

/* One FAQ answer: opens on click and asks whether it helped.
   source = "faq" on the FAQ page and the home page, "form" under the request form: there a "yes"
   means that the student does not have to send a request.
   onHelped(article) is called after a "yes". Example answers are marked for staff only (the
   FAQ editor); students see one note above the list instead of a mark on every answer. */
function faqItem(article, source, onHelped) {
  let counted = false;
  const feedback = h("div", { class: "faq-feedback" });
  const answer = (helpful) => {
    feedback.replaceChildren(helpful ? t("Thank you, good to know!") : t("Thanks. Send a request and the desk will help you."));
    api(`/api/faq/${article.id}/feedback`, { method: "POST", body: { helpful, source } }).catch(() => {});
    if (helpful && onHelped) onHelped(article);
  };
  feedback.append(
    h("span", {}, source === "form" ? t("Did this answer your question?") : t("Did this help?")),
    h("button", { class: "btn btn-quiet btn-small", type: "button", onclick: () => answer(true) },
      source === "form" ? t("Yes, I do not need to send a request") : t("Yes")),
    h("button", { class: "btn btn-quiet btn-small", type: "button", onclick: () => answer(false) }, t("No")));

  const item = h("details", { class: "faq-item" },
    h("summary", {}, h("span", {}, article.question)),
    h("div", { class: "faq-answer" }, article.answer),
    feedback);
  item.addEventListener("toggle", () => {
    if (item.open && !counted) {          // count every answer once per visit
      counted = true;
      api(`/api/faq/${article.id}/view`, { method: "POST" }).catch(() => {});
    }
  });
  return item;
}

/* One tooltip for the whole page; it follows the pointer or a focused element. */
const tooltip = {
  el: null,
  show(x, y, ...content) {
    if (!this.el) {
      this.el = h("div", { class: "tooltip", role: "status" });
      document.body.append(this.el);
    }
    this.el.replaceChildren(...content);
    this.el.hidden = false;
    const box = this.el.getBoundingClientRect();
    const left = Math.min(Math.max(8, x + 14), window.innerWidth - box.width - 8);
    const top = y + 16 + box.height > window.innerHeight ? y - box.height - 12 : y + 16;
    this.el.style.left = `${left}px`;
    this.el.style.top = `${Math.max(8, top)}px`;
  },
  hide() {
    if (this.el) this.el.hidden = true;
  },
};

/* ---- form fields: point at the one that is missing or wrong ----------------- */
function markField(input, message) {
  input.setAttribute("aria-invalid", "true");
  let note = document.getElementById(`${input.id}-error`);
  if (!note) {
    note = h("p", { class: "field-error", id: `${input.id}-error` });
    (input.closest(".password-field") || input).insertAdjacentElement("afterend", note);
  }
  note.textContent = message;
  input.setAttribute("aria-describedby", note.id);
}

function clearFields(form) {
  form.querySelectorAll("[aria-invalid]").forEach((input) => {
    input.removeAttribute("aria-invalid");
    input.removeAttribute("aria-describedby");
  });
  form.querySelectorAll(".field-error").forEach((note) => note.remove());
}

/* ---- student pages: who is signed in, and the navigation ------------------ */
async function initStudentNav(active) {
  let me = { loggedIn: false };
  try {
    me = await api("/api/student/me");
  } catch {
    /* the page still shows what it can */
  }
  // a temporary password from the admin has to be replaced before anything else
  if (me.loggedIn && me.mustChangePassword && active !== "account") {
    window.location.href = "/student-account.html";
    return me;
  }
  const nav = $("#studentNav");
  if (nav && me.loggedIn) {
    // "My requests (1)": the department answered and the student has not opened it yet
    const unread = me.unreadAnswers || 0;
    const news = unread ? [h("span", { class: "count", "aria-hidden": "true" }, formatNumber(unread)),
      h("span", { class: "visually-hidden" }, tn("{n} new answer", "{n} new answers", unread))] : null;
    sideNav(nav, active, [
      ["new", t("New request"), "/", "new"],
      ["mine", t("My requests"), "/my-requests.html", "list", news],
      ["faq", t("FAQ"), "/faq.html", "faq"],
    ], { href: "/student-account.html", name: me.name, note: t("My account"), logout: studentLogout });
  } else if (nav) {
    // a guest: signing in and the FAQ are on the page itself, so the top bar keeps only the way to
    // the staff side and the language menu; the same link twice on a screen was defect D-10
    nav.replaceChildren(h("a", { class: "role", href: "/department-login.html" }, icon("staff"),
      h("span", { class: "role-text" }, t("For staff"))),
      ...nav.querySelectorAll(".lang-switch"));
  }
  return me;
}

async function studentLogout() {
  forgetDraft();
  try {
    await api("/api/student/logout", { method: "POST" });
  } finally {
    window.location.href = "/";
  }
}

/* ---- the request being written ----------------------------------------------
   While the student types, the form keeps its text in this browser tab (sessionStorage), so a
   sign-in that ran out does not cost the text (defect D-01): after signing in again the text is
   back. Only the same student gets it back; signing out forgets it. See public/app.js. */
const DRAFT_KEY = "requestDraft";

function forgetDraft() {
  try {
    window.sessionStorage.removeItem(DRAFT_KEY);
  } catch {
    /* storage is switched off: nothing was kept */
  }
}

// What the sign-in pages say when "Sign in with Google" did not work (?google=... in the
// address, see google_callback in app/routes_accounts.py). `domains` = "@sdu.edu.kz".
function googleProblem(code, domains, account) {
  if (code === "cancelled") return t("Signing in with Google was cancelled.");
  if (code === "domain") return t("Only university Google accounts can sign in here: {domains}.", { domains });
  if (code === "no_account") {
    return account === "staff"
      ? t("There is no active staff account with this Google email. Staff accounts are made by the help desk admin.")
      : t("This account is switched off. Please write to the help desk administrator.");
  }
  return t("Google could not confirm the sign-in. Please try again.");
}

// The sign-in page, coming back to this page afterwards.
function studentLoginLink(mode) {
  const next = encodeURIComponent(window.location.pathname + window.location.search);
  return `/student-login.html?next=${next}${mode ? `&mode=${mode}` : ""}`;
}

/* ---- staff pages: check the login and draw the navigation ---------------- */
async function initStaffPage(active) {
  const me = await api("/api/auth/me");
  if (!me.loggedIn) {
    window.location.href = "/department-login.html";
    return null;
  }
  if (me.mustChangePassword && active !== "account") {
    window.location.href = "/account.html";      // a temporary password has to be replaced first
    return null;
  }
  const unit = me.isAdmin ? t("Admin") : departmentName(me.departmentLabels[me.department] || me.department);
  // the daily work first; the pages only an admin opens sit in a group of their own below
  const pages = me.mustChangePassword ? [] : [
    ["requests", t("Requests"), "/dashboard.html", "inbox"],
    ["analytics", t("Analytics"), "/analytics.html", "chart"],
    ["templates", t("Templates"), "/templates.html", "template"],
    ["faq", t("FAQ"), "/faq-admin.html", "faq"],
    ...(me.isAdmin ? [
      t("Administration"),
      ["staff", t("Staff"), "/staff.html", "people"],
      ["students", t("Students"), "/students.html", "students"],
      ["routing", t("Routing"), "/routing.html", "routing"],
      ["model", t("About the system"), "/model.html", "about"],
      // for a defense: the server opens this page only in demo mode (app/routes_check.py)
      ...(me.demoMode ? [["check", t("System check"), "/system-check.html", "verify"]] : []),
    ] : []),
  ];
  sideNav($("#staffNav"), active, pages, { href: "/account.html", name: me.name, note: unit, logout });
  return me;
}

/* ---- the menu on the left, for a signed-in student or staff member ------------------------
   The sections in a column at the left edge of the page. Folded, it shows only their icons; it
   slides out with the names while the mouse is over it or the keyboard is in it (styles.css).
   A phone or a tablet has no mouse to point with: there it opens from "☰ Menu" in the top bar.
   items: [key, name, address, icon, extra], or a text: the name of a group ("Administration").
   account: { href, name, note, logout }: the account at the bottom, then "Log out". */
function sideNav(nav, active, items, account) {
  const language = nav.querySelector(".lang-switch") || $(".topbar .lang-switch");
  const here = (key) => (key === active ? { class: "side-link active", "aria-current": "page" } : { class: "side-link" });
  const entry = (item) => (typeof item === "string"
    ? h("p", { class: "side-group" }, h("span", { class: "side-label" }, item))
    : h("a", { ...here(item[0]), href: item[2] }, icon(item[3]), h("span", { class: "side-label" }, item[1]), item[4]));
  nav.replaceChildren(...items.map(entry),
    h("div", { class: "side-foot" },
      h("a", { ...here("account"), href: account.href },
        h("span", { class: "side-avatar", "aria-hidden": "true" }, initials(account.name)),
        h("span", { class: "side-label side-me" }, h("strong", {}, account.name), h("small", {}, account.note))),
      h("button", { class: "side-link", type: "button", onclick: account.logout },
        icon("logout"), h("span", { class: "side-label" }, t("Log out")))));
  if (nav.classList.contains("side-nav")) return;          // drawn before: only the links change
  const topbar = document.querySelector(".topbar");
  if (language) topbar.append(language);                   // the language menu stays in the top bar
  nav.classList.replace("nav", "side-nav");
  topbar.after(nav);
  document.body.classList.add("has-side-nav");
  addMenuButton(topbar, nav);
}

// "Aliya Nurlanova" -> "AN": the round mark of the account while the menu is folded
function initials(name) {
  const words = String(name || "").trim().split(/\s+/).filter(Boolean);
  return words.slice(0, 2).map((word) => Array.from(word)[0]).join("").toUpperCase() || "?";
}

// The icons of the menu, drawn with lines in a 24 px square like the icons in the HTML files.
const ICONS = {
  new: [["rect", { x: 4, y: 4, width: 16, height: 16, rx: 3 }], ["path", { d: "M12 8v8M8 12h8" }]],
  list: [["path", { d: "M9 6h11M9 12h11M9 18h11M4.5 6h.01M4.5 12h.01M4.5 18h.01" }]],
  faq: [["circle", { cx: 12, cy: 12, r: 9 }], ["path", { d: "M9.5 9.5a2.5 2.5 0 1 1 3.4 2.3c-.6.3-.9.8-.9 1.5v.5M12 17h.01" }]],
  inbox: [["path", { d: "M4 13l2.2-7.4A2 2 0 0 1 8.1 4h7.8a2 2 0 0 1 1.9 1.6L20 13v5a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2z" }],
    ["path", { d: "M4 13h4.5l1.5 2.5h4l1.5-2.5H20" }]],
  chart: [["path", { d: "M4 20h16M7 16v-5M12 16V6M17 16v-8" }]],
  template: [["path", { d: "M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" }], ["path", { d: "M14 3v5h5M9 13h6M9 17h4" }]],
  staff: [["path", { d: "M12 3l7 3v5c0 5-3 8-7 10-4-2-7-5-7-10V6l7-3z" }]],
  people: [["circle", { cx: 9, cy: 8, r: 3.5 }], ["path", { d: "M3 20c0-3.5 2.7-6 6-6s6 2.5 6 6M16 4.6a3.5 3.5 0 0 1 0 6.8M17.5 14.2c2 .7 3.5 2.8 3.5 5.8" }]],
  students: [["path", { d: "M2 9l10-5 10 5-10 5z" }], ["path", { d: "M6 11v5c3.5 2.7 8.5 2.7 12 0v-5" }]],
  routing: [["circle", { cx: 6, cy: 5, r: 2 }], ["circle", { cx: 18, cy: 5, r: 2 }], ["circle", { cx: 12, cy: 19, r: 2 }],
    ["path", { d: "M6 7v1a4 4 0 0 0 4 4h4a4 4 0 0 0 4-4V7M12 12v5" }]],
  about: [["circle", { cx: 12, cy: 12, r: 9 }], ["path", { d: "M12 11v6M12 7.5h.01" }]],
  verify: [["rect", { x: 5, y: 5, width: 14, height: 16, rx: 2 }], ["path", { d: "M9 5V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v1M9 13.5l2.2 2.2L15 11.5" }]],
  logout: [["path", { d: "M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9" }]],
  globe: [["circle", { cx: 12, cy: 12, r: 9 }],
    ["path", { d: "M3 12h18M12 3c2.5 2.7 3.8 5.7 3.8 9s-1.3 6.3-3.8 9M12 3c-2.5 2.7-3.8 5.7-3.8 9s1.3 6.3 3.8 9" }]],
  chevron: [["path", { d: "M6 9l6 6 6-6" }]],
  check: [["path", { d: "M5 12l5 5 9-10" }]],
};

function icon(name, cls = "icon") {
  return svg("svg", { class: cls, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", "stroke-width": 2,
    "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" },
    ICONS[name].map(([tag, attrs]) => svg(tag, attrs)));
}

async function logout() {
  try {
    await api("/api/auth/logout", { method: "POST" });
  } finally {
    window.location.href = "/department-login.html";
  }
}

/* ---- the static texts of the page and the language menu ------------------------- */
// Translates the texts written in the HTML file: every text and the placeholder,
// aria-label and title of every element. Texts filled in by the scripts use t() instead.
function translatePage() {
  document.documentElement.lang = LANG;
  if (LANG === "en") return;
  document.title = t(document.title);
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const texts = [];
  while (walker.nextNode()) texts.push(walker.currentNode);
  for (const node of texts) {
    const key = node.nodeValue.replace(/\s+/g, " ").trim();
    const translated = (DICTIONARY.texts || {})[key];
    if (key && typeof translated === "string") {
      // keep the spaces around the text: they separate it from links and icons next to it
      const before = /^\s/.test(node.nodeValue) ? " " : "";
      const after = /\s$/.test(node.nodeValue) ? " " : "";
      node.nodeValue = before + translated + after;
    }
  }
  for (const attribute of ["placeholder", "aria-label", "title"]) {
    document.querySelectorAll(`[${attribute}]`).forEach((element) =>
      element.setAttribute(attribute, t(element.getAttribute(attribute))));
  }
}

// The language of the site, in the top bar: a button with a globe and the code of the language,
// and under it a list with the name of every language in itself and, below, in the language of
// the page. The choice is remembered in this browser.
const LANGUAGE_LABELS = { en: "English", ru: "Russian", kk: "Kazakh" };     // the names the server uses
const LANGUAGE_CODES = { en: "EN", ru: "RU", kk: "KZ" };                     // on the button
const LANGUAGE_ORDER = ["kk", "ru", "en"];                                    // the state language first

function chooseLanguage(code) {
  const address = new URL(window.location.href);
  rememberLanguage(code);
  try {
    window.localStorage.setItem(LANGUAGE_KEY, code);
    address.searchParams.delete("lang");
  } catch {
    address.searchParams.set("lang", code);      // storage is switched off: keep it in the address
  }
  window.location.href = address.toString();
}

function languageMenu() {
  const list = h("ul", { class: "lang-list" }, LANGUAGE_ORDER.map((code) => {
    const native = LANGUAGES[code];
    const here = languageName(LANGUAGE_LABELS[code]);
    const current = code === LANG;
    return h("li", {}, h("button", { class: "lang-option", type: "button", lang: code,
      "aria-current": current ? "true" : null, onclick: () => (current ? fold(false, true) : chooseLanguage(code)) },
      h("strong", {}, native),
      here.toLowerCase() !== native.toLowerCase() ? h("small", { lang: LANG }, here) : null,
      current ? icon("check") : null));
  }));
  const panel = h("div", { class: "lang-menu", id: "languageList", hidden: true },
    h("p", { class: "lang-title" }, t("Language of the site")), list,
    h("p", { class: "lang-note" }, t("The choice is kept in this browser.")));
  const button = h("button", { class: "role lang-btn", type: "button", "aria-expanded": "false",
    "aria-controls": panel.id, "aria-label": t("Language: {language}", { language: LANGUAGES[LANG] }) },
    icon("globe"), h("span", { "aria-hidden": "true" }, LANGUAGE_CODES[LANG]), icon("chevron", "icon chev"));
  const wrapper = h("div", { class: "lang-switch" }, button, panel);
  const options = () => [...list.querySelectorAll("button")];

  // open or close the list; closed with Escape or by a choice, the keyboard goes back to the button
  function fold(open, backToButton) {
    panel.hidden = !open;
    button.setAttribute("aria-expanded", String(open));
    if (open) (list.querySelector('[aria-current="true"]') || options()[0]).focus();
    else if (backToButton) button.focus();
  }
  button.addEventListener("click", () => fold(panel.hidden));
  wrapper.addEventListener("keydown", (event) => {
    if (panel.hidden) return;
    const all = options();
    const at = all.indexOf(document.activeElement);
    if (event.key === "Escape") {
      event.stopPropagation();           // only this list closes, not the menu on the left
      fold(false, true);
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      all[(at + (event.key === "ArrowDown" ? 1 : all.length - 1)) % all.length].focus();
    } else if (event.key === "Home" || event.key === "End") {
      event.preventDefault();
      all[event.key === "Home" ? 0 : all.length - 1].focus();
    }
  });
  document.addEventListener("click", (event) => {
    if (!panel.hidden && !wrapper.contains(event.target)) fold(false);
  });
  wrapper.addEventListener("focusout", (event) => {     // Tab out of the list closes it
    if (!panel.hidden && event.relatedTarget && !wrapper.contains(event.relatedTarget)) fold(false);
  });
  return wrapper;
}

// "Show" inside every password field: on a phone the student can check what was typed before
// signing in. The field turns back into dots with "Hide".
function addPasswordToggles() {
  document.querySelectorAll('input[type="password"]').forEach((input) => {
    const button = h("button", { class: "password-toggle", type: "button", "aria-pressed": "false",
      "aria-label": t("Show the password") }, t("Show"));
    button.addEventListener("click", () => {
      const show = input.type === "password";
      input.type = show ? "text" : "password";
      button.textContent = show ? t("Hide") : t("Show");
      button.setAttribute("aria-pressed", String(show));
      button.setAttribute("aria-label", show ? t("Hide the password") : t("Show the password"));
    });
    const field = h("div", { class: "password-field" });
    input.replaceWith(field);
    field.append(input, button);
  });
}

// "Skip to content", the first thing a keyboard reaches: one Tab and Enter jump over the menu.
function addSkipLink() {
  const main = document.querySelector("main");
  if (!main) return;
  main.id = main.id || "main";          // not "content": two pages fill a <div id="content"> inside it
  main.tabIndex = -1;                   // the jump moves the keyboard focus there too
  document.body.prepend(h("a", { class: "skip-link", href: `#${main.id}` }, t("Skip to content")));
}

// On a phone or a tablet the menu on the left stays hidden, so the first screen shows the page
// itself (defect D-03): "☰ Menu" at the start of the top bar opens it over the page (styles.css
// shows the button only there). Escape or a tap beside the menu closes it.
function addMenuButton(topbar, nav) {
  const button = h("button", { class: "role menu-toggle", type: "button", "aria-expanded": "false",
    "aria-controls": nav.id }, h("span", { class: "menu-icon", "aria-hidden": "true" }, "☰"),
    h("span", { class: "role-text" }, t("Menu")));
  const isOpen = () => document.body.classList.contains("side-open");
  const fold = (open) => {
    document.body.classList.toggle("side-open", open);
    button.setAttribute("aria-expanded", String(open));
  };
  button.addEventListener("click", () => {
    fold(!isOpen());
    if (isOpen()) nav.querySelector("a, button").focus();
  });
  document.addEventListener("click", (event) => {
    if (isOpen() && !nav.contains(event.target) && !button.contains(event.target)) fold(false);
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && isOpen()) {
      fold(false);
      button.focus();
    }
  });
  topbar.prepend(button);
  // the menu starts under the top bar, which is higher when its line wraps on a narrow phone
  const measure = () => document.documentElement.style.setProperty("--topbar-h", `${topbar.offsetHeight}px`);
  measure();
  if (window.ResizeObserver) new ResizeObserver(measure).observe(topbar);
  else window.addEventListener("resize", measure);
}

translatePage();
addSkipLink();
addPasswordToggles();
// The language menu is the last item of the links of a guest, so that on a narrow phone they move
// to the next line together. Signed in, the links go to the menu on the left (sideNav) and the
// language menu stays alone at the right end of the top bar.
const topbarNav = document.querySelector(".topbar .nav");
(topbarNav || document.querySelector(".topbar"))?.append(languageMenu());
// a staff page always gets the menu on the left: its room is kept at once, so the page does not
// jump sideways when the menu arrives after the sign-in check
if ($("#staffNav")) document.body.classList.add("has-side-nav");
