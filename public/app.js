// Home page. A signed-in student sends a request here (the category is not chosen: the AI
// decides it) and sees the open requests next to the form. A guest sees what the service is,
// can search the answers without an account, and learns how it works and how soon it answers.
"use strict";

const form = $("#requestForm");
const formMessage = $("#formMessage");
const submitButton = form.querySelector("button[type=submit]");
const submitLabel = $("#submitLabel");
const subjectBox = $("#subject");
const problemBox = $("#problem");
const detailsBox = $("#details");
const counter = $("#counter");
const suggestionsBox = $("#faqSuggestions");
const unclearBox = $("#unclearBox");          // "Send anyway", after "we could not understand the description"
const sendAnywayButton = $("#sendAnywayBtn");
const FIELDS = { subject: subjectBox, problem: problemBox, details: detailsBox };   // names the server uses
const SUGGEST_DELAY_MS = 600;      // wait until the student stops typing for a moment

let limits = { problemMin: 10, problemMax: 4000, subjectMax: 120, detailsMax: 1000, suggestMinChars: 12 };
let suggestTimer = null;
let suggestRun = 0;                // number of the latest search: answers that come back late are ignored
let shownIds = "";                 // the answers on the screen now
let draftOwner = null;             // email of the signed-in student: only they get a kept text back
const formFiles = [];              // a screenshot or a document, sent right after the request

function updateCounter() {
  counter.textContent = `${problemBox.value.length} / ${limits.problemMax}`;
}

/* ---- the text is kept while the student types (DRAFT_KEY in public/common.js) ------- */
function readDraft() {
  try {
    return JSON.parse(window.sessionStorage.getItem(DRAFT_KEY) || "null");
  } catch {
    return null;                   // storage is switched off or the text is damaged
  }
}

function saveDraft() {
  const draft = { owner: draftOwner, subject: subjectBox.value, problem: problemBox.value, details: detailsBox.value };
  try {
    if (draft.subject.trim() || draft.problem.trim() || draft.details.trim()) {
      window.sessionStorage.setItem(DRAFT_KEY, JSON.stringify(draft));
    } else {
      window.sessionStorage.removeItem(DRAFT_KEY);
    }
  } catch {
    /* storage is switched off: the form works as before, without a kept text */
  }
}

// After signing in again: the text is back in the form. A text of another student is dropped.
function restoreDraft() {
  const draft = readDraft();
  if (!draft) return;
  if (draft.owner !== draftOwner) {
    forgetDraft();
    return;
  }
  subjectBox.value = draft.subject || "";
  problemBox.value = draft.problem || "";
  detailsBox.value = draft.details || "";
  $("#draftBack").hidden = !(draft.subject || draft.problem || draft.details);
  updateCounter();
  scheduleSuggestions();
}

/* ---- answers from the FAQ ---------------------------------------------------
   While the student types, the server looks for similar FAQ answers. If one of
   them helps, the request does not have to be sent. This is only a hint: when the
   search fails, the form works as before. */
function hideSuggestions() {
  shownIds = "";
  suggestionsBox.hidden = true;
  suggestionsBox.replaceChildren();
}

function showSolved() {
  suggestionsBox.append(h("div", { class: "suggestions-done" },
    h("strong", {}, t("Glad it helped!")),
    h("span", {}, t("You do not need to send this request.")),
    h("button", { class: "btn btn-quiet btn-small", type: "button", onclick: () => {
      form.reset();
      forgetDraft();
      clearFields(form);
      updateCounter();
      hideSuggestions();
    } }, t("Clear the form"))));
}

async function suggest(text) {
  const run = ++suggestRun;
  let found;
  try {
    found = await api("/api/faq/suggest", { method: "POST", body: { text } });
  } catch {
    return;
  }
  if (run !== suggestRun) return;                                 // the student has typed more since
  if (suggestionsBox.querySelector("details[open]")) return;      // do not move an answer that is being read
  const ids = found.map((article) => article.id).join(",");
  if (ids === shownIds) return;
  if (!found.length) {
    hideSuggestions();
    return;
  }
  shownIds = ids;
  suggestionsBox.replaceChildren(
    h("h2", {}, t("These answers may help")),
    h("p", { class: "note" }, t("Open one to read it. If it answers your question, you do not need to send a request.")),
    h("div", { class: "faq-list" }, found.map((article) => faqItem(article, "form", showSolved))));
  suggestionsBox.hidden = false;
}

// The FAQ search reads the subject and the description together.
function scheduleSuggestions() {
  clearTimeout(suggestTimer);
  const text = `${subjectBox.value} ${problemBox.value}`.trim();
  if (text.length < limits.suggestMinChars) {
    suggestRun += 1;
    hideSuggestions();
    return;
  }
  suggestTimer = setTimeout(() => suggest(text), SUGGEST_DELAY_MS);
}

subjectBox.addEventListener("input", scheduleSuggestions);
problemBox.addEventListener("input", () => {
  updateCounter();
  scheduleSuggestions();
  unclearBox.hidden = true;        // a new description is checked again when it is sent
});
[subjectBox, problemBox, detailsBox].forEach((box) => box.addEventListener("input", saveDraft));

/* ---- typical requests ------------------------------------------------------------
   A button fills in the subject and the lines a department needs in the first message, so
   nobody has to ask for them later. These are examples: the team agrees the lines with the
   departments and changes them here (and their translations in public/lang/ru.js and kk.js). */
const TYPICAL_FORMS = [
  { label: t("Certificate"), subject: t("I need a certificate"),
    lines: [t("Which certificate:"), t("Where it will be presented:"), t("Language of the certificate:"),
      t("Paper or electronic:")] },
  { label: t("Exam retake"), subject: t("Exam retake"),
    lines: [t("Course code and name:"), t("Teacher:"), t("Date of the exam:"), t("Why a retake is needed:")] },
  { label: t("Payment"), subject: t("Question about a payment"),
    lines: [t("Contract number:"), t("Semester:"), t("Date and amount of the payment:"), t("What is wrong:")] },
];
let filledByForm = { subject: "", details: "" };     // what the last button wrote: it may be replaced

function useTypicalForm(form) {
  const own = (box, filled) => box.value.trim() && box.value !== filled;     // typed by the student
  if ((own(subjectBox, filledByForm.subject) || own(detailsBox, filledByForm.details))
      && !window.confirm(t("Replace the subject and the additional details with the lines of \"{form}\"?", { form: form.label }))) {
    return;
  }
  filledByForm = { subject: form.subject, details: form.lines.map((line) => `${line} `).join("\n") };
  subjectBox.value = filledByForm.subject;
  detailsBox.value = filledByForm.details;
  $("#typicalForms").querySelectorAll("button").forEach((button) =>
    button.setAttribute("aria-pressed", String(button.textContent === form.label)));
  saveDraft();
  scheduleSuggestions();
  problemBox.focus();         // the student still describes the problem in own words
}

$("#typicalForms").replaceChildren(...TYPICAL_FORMS.map((form) =>
  h("button", { class: "chip-button", type: "button", "aria-pressed": "false", onclick: () => useTypicalForm(form) },
    form.label)));

/* ---- sending ------------------------------------------------------------------ */
function checkFields(data) {
  const problems = [];
  if (!data.subject) problems.push([subjectBox, t("Please enter a subject.")]);
  if (!data.problem) problems.push([problemBox, t("Please describe your problem.")]);
  else if (data.problem.length < limits.problemMin) {
    problems.push([problemBox, t("Please describe your problem in a little more detail.")]);
  }
  return problems;
}

function formData() {
  return { subject: subjectBox.value.trim(), problem: problemBox.value.trim(), details: detailsBox.value.trim() };
}

async function send(data) {
  formMessage.textContent = "";
  unclearBox.hidden = true;
  clearFields(form);
  submitButton.disabled = sendAnywayButton.disabled = true;
  submitLabel.textContent = t("Sending...");
  try {
    const result = await api("/api/requests", { method: "POST", body: data });
    forgetDraft();
    const code = encodeURIComponent(result.trackingCode);
    let filesFailed = "";
    try {
      // quiet: the department gets the email about the new request, not one more per file
      await uploadFiles(`/api/track/${code}/files`, formFiles, true);
    } catch {
      filesFailed = "&files=failed";       // the request is sent; the files can be added on its page
    }
    window.location.href = `/submitted.html?code=${code}${filesFailed}`;
  } catch (error) {
    if (error.status === 401) {                   // signed out meanwhile: the text waits in this tab
      saveDraft();
      window.location.href = studentLoginLink();
      return;
    }
    const input = FIELDS[error.field];
    if (input) {
      markField(input, error.message);
      input.focus();
    } else {
      formMessage.textContent = error.message;
    }
    // The description does not look like real words: rewrite it, or send it as it is.
    unclearBox.hidden = error.code !== "unclear_text";
    submitButton.disabled = sendAnywayButton.disabled = false;
    submitLabel.textContent = t("Send Request");
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const data = formData();
  const problems = checkFields(data);
  if (problems.length) {
    clearFields(form);
    unclearBox.hidden = true;
    problems.forEach(([input, message]) => markField(input, message));
    problems[0][0].focus();
    formMessage.textContent = t("Please fill in the marked fields.");
    return;
  }
  send(data);
});

sendAnywayButton.addEventListener("click", () => send({ ...formData(), sendUnclear: true }));

/* ---- how it works, on an example ---------------------------------------------------------
   What the AI really gives the example text on the page: IT, priority High (checked by
   tests/test_pages.py in the three languages). The department name and the deadline come
   from the settings of the site, so the example changes with them. */
const HOME_EXAMPLE = { department: "IT", priority: "High" };

function drawExample(config) {
  const label = (config.departmentLabels || {})[HOME_EXAMPLE.department] || HOME_EXAMPLE.department;
  $("#exampleRoute").replaceChildren(
    chip(departmentName(label), "chip-purple"),
    chip(t("answer within {time}", { time: slaText(config.slaHours[HOME_EXAMPLE.priority], config.workHours) }), "chip-outline"));
  const workTime = workTimeText(config.workHours, config.daysOff, config.holidays);
  $("#exampleDaysOff").textContent = workTime;
  $("#exampleDaysOff").hidden = !workTime;
}

// the status line of the request page, as it looks while the department works on it
function drawExampleStatus() {
  const steps = [t("Received"), t("In progress"), statusName("Resolved")];
  $("#exampleStatus").replaceChildren(h("div", { class: "stepper",
    role: "img", "aria-label": t("Status: {status}", { status: statusName("In Progress") }) },
  steps.map((label, index) => h("div", { class: `step ${index < 2 ? "done" : ""}`.trim() }, label))));
}

/* ---- next to the form: the student's open requests ------------------------------------ */
async function drawOpenRequests() {
  let requests;
  try {
    requests = await api("/api/student/requests");
  } catch {
    return;                                        // the form works without this list
  }
  const open = requests.filter((item) => item.status !== "Resolved").slice(0, 5);
  $("#openList").replaceChildren(...(open.length ? open.map((item) => {
    let hint = null;
    if (item.unread) hint = chip(t("New answer"), "chip-alert");
    else if (item.waitingForStudent) hint = chip(t("The desk is waiting for your answer"), "chip-alert");
    return h("li", {}, h("a", { href: `/track.html?code=${encodeURIComponent(item.trackingCode)}` },
      h("strong", {}, item.subject), statusChip(item.status),
      h("span", { class: "meta" }, t("ID {code} · {department}", { code: item.trackingCode,
        department: departmentName(item.departmentLabel) })),
      hint ? h("span", { class: "side-hint" }, hint) : null));
  }) : [h("li", { class: "note" }, t("No open requests. Everything you send will be here."))]));
  $("#sidePanel").hidden = false;
  $("#homeGrid").classList.add("with-side");
}

/* ---- a guest: the answers without an account ------------------------------------------ */
let guestTimer = null;
let guestRun = 0;

async function searchAsGuest(text) {
  const run = ++guestRun;
  let found;
  try {
    found = await api("/api/faq/suggest", { method: "POST", body: { text, limit: 5 } });
  } catch {
    return;
  }
  if (run !== guestRun) return;                   // more was typed since: a newer search is coming
  $("#guestResults").replaceChildren(found.length
    ? h("div", { class: "faq-list" }, found.map((article) => faqItem(article, "faq")))
    : h("p", { class: "note" }, t("Nothing similar found. Try other words, or send a request and the desk will help you.")));
}

async function startGuest(config) {
  $("#signInLink").href = studentLoginLink();
  $("#registerLink").href = studentLoginLink("register");
  $("#draftKept").hidden = !readDraft();         // "your text is kept": it comes back after signing in
  $("#guestHome").hidden = false;
  drawExampleStatus();
  $("#guestSearch").addEventListener("input", (event) => {
    clearTimeout(guestTimer);
    const text = event.target.value.trim();
    if (text.length < limits.suggestMinChars) {
      guestRun += 1;
      $("#guestResults").replaceChildren();
      return;
    }
    guestTimer = setTimeout(() => searchAsGuest(text), SUGGEST_DELAY_MS);
  });
  if (config) {
    drawExample(config);
    if (config.privacy.contact) {
      const link = $("#contactLink");
      link.href = `mailto:${config.privacy.contact}`;
      link.textContent = config.privacy.contact;
      $("#contactLine").hidden = false;
    }
  }
  // the answers students open most, in the language of the page
  try {
    const data = await api("/api/faq");
    const byId = new Map(data.articles.map((article) => [article.id, article]));
    const popular = (data.popular[LANG] || []).map((id) => byId.get(id)).filter(Boolean);
    if (popular.length) {
      $("#popularList").replaceChildren(...popular.map((article) => faqItem(article, "faq")));
      $("#popularDemo").hidden = !popular.some((article) => article.isDemo);   // never pass examples off as real rules
      $("#popularPanel").hidden = false;
    }
  } catch {
    /* the page works without them */
  }
}

/* ---- start ----------------------------------------------------------------------- */
async function start() {
  const [me, config] = await Promise.all([
    initStudentNav("new"),
    api("/api/config").catch(() => null),          // the form still works with the default limits
  ]);
  if (config) limits = config.limits;
  subjectBox.maxLength = limits.subjectMax;
  problemBox.maxLength = limits.problemMax;
  detailsBox.maxLength = limits.detailsMax;
  updateCounter();

  if (!me.loggedIn) {
    startGuest(config);
    return;
  }
  $("#sendingAs").textContent = t("Sending as {name} ({email})", { name: me.name, email: me.email });
  draftOwner = me.email;
  restoreDraft();
  $("#formFiles").replaceChildren(filePicker("requestFiles", formFiles, config ? config.fileLimitMb : 5));
  $("#formCard").hidden = false;
  drawOpenRequests();
}

start();
