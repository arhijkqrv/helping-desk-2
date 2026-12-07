// System check (Sprint 7, the admin of a demo site): one request goes through the whole system
// step by step (app/examples.py), and the automatic check finds a training defect and confirms
// its fix (app/system_check.py).
"use strict";

const errorBox = $("#pageError");
const nextButton = $("#nextButton");
const againButton = $("#againButton");
const runButton = $("#runButton");
const fixButton = $("#fixButton");
const defectSelect = $("#defectSelect");

// Steps 1-3 happen in the same second, when the student sends the form: the page shows them
// one by one. Every later step appears when it happens.
const AT_ONCE = 3;

const state = {
  me: null,
  examples: [],
  example: "",          // the key of the example on the screen
  shown: {},            // key -> how many steps are on the screen
  actions: 0,           // grows when a button starts and ends its work: see refreshExamples()
  first: null,          // the result of the check (with the defect)
  second: null,         // the result of the check after the fix
};

function showError(message) {
  errorBox.textContent = message;
  errorBox.hidden = !message;
}

/* ------------------------------------------------------------------- texts */
const STEP_TITLES = {
  sent: t("The student sends a request"),
  read: t("The AI reads the text"),
  routed: t("The department gets the request"),
  review: t("The request waits for a manual check"),
  moved: t("A person sends the request to its department"),
  asked: t("The department asks a question"),
  answered: t("The student answers"),
  solved: t("The department solves the problem"),
  reopened: t("The student reopens the request"),
  solved_again: t("The department solves it again"),
  rated: t("The student rates the answer"),
};

function stepText(step, example) {
  const r = example.request;
  const department = departmentName(example.department);
  const person = r.assigneeName || department;
  const sure = { confidence: percent(r.ai.confidence), threshold: percent(r.threshold),
    category: categoryName(r.ai.category) };
  if (step === "sent") {
    return t("{student} sends the form and gets the ID at once. This ID has to stay the same until the end.",
      { student: example.student });
  }
  if (step === "read") {
    return example.manualCheck
      ? t("The AI is only {confidence} sure (best guess: {category}). This is below the threshold of {threshold}, so it does not choose the department itself.", sure)
      : t("The AI finds the language, the topic and the priority. It is {confidence} sure, so the request goes on without a manual check.", sure);
  }
  if (step === "routed") {
    return t("By the routing rules the request goes to {department}. Other departments do not see it.", { department });
  }
  if (step === "review") {
    return t("The request goes to {department}: a person has to read it first.", { department: departmentName(example.checkedBy) });
  }
  if (step === "moved") {
    return t("A person has read the request and sends it to {department}. The student sees the new department.", { department });
  }
  if (step === "asked") {
    return t("{person} writes to the student and waits for the answer: the deadline clock stops. The internal note stays inside the department.", { person });
  }
  if (step === "answered") {
    return t("The department sees the answer, the work goes on and the deadline clock runs again.");
  }
  if (step === "solved") {
    return t("{person} answers and closes the request. Now the student can rate the answer or reopen the request.", { person });
  }
  if (step === "reopened") {
    return t("The problem is still there. The student reopens the same request: no new form and no new ID.");
  }
  if (step === "solved_again") return t("{person} closes the same request for the second time.", { person });
  return t("The department sees the rating, and the analytics count it.");
}

const SIDE_LINES = {
  id: t("Request ID"),
  subject: t("Subject and text"),
  department: t("Department"),
  status: t("Status"),
  messages: t("Messages"),
};

const DEFECT_NAMES = {
  department: t("A request goes to the wrong department"),
  note: t("The student can read an internal note"),
  clock: t("The deadline clock does not stop while the department waits for the student"),
  answer: t("The student's answer does not reach the department"),
  id: t("A reopened request gets a new ID"),
};

const STAGE_NAMES = {
  sending: t("Sending"),
  reading: t("Reading by the AI"),
  routing: t("Routing"),
  tracking: t("Tracking"),
  conversation: t("Conversation"),
  feedback: t("Solving, reopening and rating"),
  analytics: t("Analytics"),
};

const departmentByKey = (name) => departmentName(state.me.departmentLabels[name] || name);
const languageByCode = (code) => languageName(LANGUAGE_LABELS[code] || code);

// every comparison of the check: its text and, when the value is not plain text, how to show it
const CHECKS = {
  id_given: [t("The student gets an ID")],
  subject_kept: [t("The subject is as the student wrote it")],
  text_kept: [t("The text is as the student wrote it")],
  status_new: [t("The status of a new request"), statusName],
  language: [t("The language of the text"), languageByCode],
  category: [t("The category the AI found"), categoryName],
  manual_check: [t("The request goes to a manual check")],
  to_manual_check: [t("The department of the manual check"), departmentByKey],
  department: [t("The department that gets the request"), departmentByKey],
  in_queue: [t("The right department finds the request in its queue")],
  only_there: [t("How many other departments see the request")],
  status_student: [t("The status the student sees"), statusName],
  my_requests: [t("How many times the request is on My requests")],
  id_student: [t("The ID the student sees")],
  id_desk: [t("The ID the department sees")],
  same_deadline: [t("The student and the department see the same deadline"), formatDateTime],
  waiting: [t("The status after the question"), statusName],
  question: [t("The student sees the question")],
  note_hidden: [t("The student sees the internal note")],
  answer: [t("The department sees the student's answer")],
  file: [t("The department sees the student's file")],
  working_again: [t("The status after the student's answer"), statusName],
  clock_stopped: [t("The deadline after waiting for the student"), formatDateTime],
  solved: [t("The status after the solution"), statusName],
  id_after_reopening: [t("The ID after reopening")],
  reopened: [t("The status after reopening"), statusName],
  solved_again: [t("The status after the second solution"), statusName],
  rating: [t("The rating the department sees")],
  counted: [t("How many requests of the department the analytics count")],
  ratings: [t("How many ratings the analytics count")],
  no_error: [t("The steps run without an error")],
};

function valueText(check, value) {
  if (value === null || value === undefined) return t("not found");
  if (value === true) return t("yes");
  if (value === false) return t("no");
  if (value === "") return "–";
  const show = (CHECKS[check] || [])[1] || String;
  return show(value);
}

/* --------------------------------------------------- the way of a request */
const current = () => state.examples.find((example) => example.key === state.example);

// After the choice the keyboard is on "Next step": Enter goes through the whole example.
function chooseExample(key) {
  state.example = key;
  rememberPlace(key);
  showError("");
  drawWay();
  nextButton.focus({ preventScroll: true });
}

function drawExamples() {
  $("#exampleButtons").replaceChildren(...state.examples.map((example) => h("button", {
    class: "example-button", type: "button", "aria-pressed": String(example.key === state.example),
    onclick: () => chooseExample(example.key) },
  h("strong", {}, example.subject),
  h("small", {}, `${languageName(example.language)} → ${example.manualCheck ? t("manual check")
    : departmentName(example.department)}`))));
}

function stepLine(step, number, shown) {
  const kind = number === shown ? "current" : number < shown ? step.state : "todo";
  return h("li", { class: kind, "aria-current": kind === "current" ? "step" : null },
    h("span", { class: "flow-mark", "aria-hidden": "true" },
      kind === "done" ? "✓" : kind === "skipped" ? "–" : String(number)),
    h("span", {}, STEP_TITLES[step.key], kind === "skipped" ? h("small", {}, t("skipped")) : null));
}

// What the step itself left behind: the text, the AI's answer, the messages or the rating.
function evidence(step, example) {
  const r = example.request;
  if (step === "sent") return requestText(example);
  if (step === "read") {
    return [h("div", { class: "ai-row section-gap" }, chip(languageName(r.languageLabel), "chip-outline"),
      chip(categoryName(r.ai.category), "chip-purple"), priorityChip(r.ai.priority),
      chip(t("{confidence} confident", { confidence: percent(r.ai.confidence) }), "chip-outline")),
    // the key words explain a decision: not sure, the AI has made none
    r.ai.keywords.length && !example.manualCheck
      ? h("div", { class: "ai-note" }, h("strong", {}, t("Key words:")), " ", r.ai.keywords.join(", ")) : null];
  }
  if (step === "rated") {
    return h("div", { class: "rating-line" }, stars(r.rating), " ", t("{rating} of 5", { rating: r.rating }),
      r.ratingComment ? ` — “${r.ratingComment}”` : "");
  }
  if (["routed", "review", "moved"].includes(step)) return null;
  if (!r.messages.length) return null;            // solved by hand without a message
  // the last messages of the same side: "note + question", "answer + file", "solution"
  const last = r.messages[r.messages.length - 1];
  let from = r.messages.length;
  while (from > 0 && r.messages[from - 1].author === last.author) from -= 1;
  return h("ol", { class: "conversation" },
    r.messages.slice(from).map((message) => messageBubble(message, message.author === "staff")));
}

const requestText = (example) => h("div", { class: "problem" }, h("strong", {}, example.subject), "\n", example.problem);

function sideValue(line, side) {
  const value = line[side];
  if (value === null || value === undefined) return t("not found");
  if (line.key === "department") return departmentName(value);
  if (line.key === "status") return statusName(value);
  if (line.key === "messages" && side === "desk" && line.notes) {
    return `${formatNumber(value)} + ${tn("{n} internal note", "{n} internal notes", line.notes)}`;
  }
  return line.key === "messages" ? formatNumber(value) : value;
}

function mark(ok) {
  return h("span", { class: `match ${ok ? "match-ok" : "match-bad"}`, role: "img",
    "aria-label": ok ? t("matches") : t("does not match") }, ok ? "✓" : "✗");
}

// What the student and the department see right now, taken from their own pages.
function sidesTable(example) {
  const { sides } = example.request;
  const allRight = sides.every((line) => line.ok);
  return [
    h("div", { class: "table-scroll section-gap" }, h("table", { class: "data sides" },
      h("thead", {}, h("tr", {}, h("td", {}), h("th", { scope: "col" }, t("The student sees")),
        h("th", { scope: "col" }, t("The department sees")), h("td", {}))),
      h("tbody", {}, sides.map((line) => h("tr", {}, h("th", { scope: "row" }, SIDE_LINES[line.key]),
        h("td", {}, sideValue(line, "student")), h("td", {}, sideValue(line, "desk")), h("td", {}, mark(line.ok))))))),
    h("p", { class: `match-note ${allRight ? "ok" : "bad"}` }, allRight
      ? t("Everything matches: the ID and the text are the same as in step 1, and the department is right.")
      : t("Something does not match: look at the lines marked ✗.")),
  ];
}

function pageLinks(example) {
  const code = encodeURIComponent(example.request.trackingCode);
  const link = (text, href) => h("a", { class: "btn btn-secondary btn-small", href, target: "_blank", rel: "noopener" }, text);
  return h("div", { class: "section-gap" },
    h("div", { class: "actions" },
      link(t("Open the student's page"), `/track.html?code=${code}`),
      link(t("Open in the queue"), `/dashboard.html?q=${code}`)),
    h("p", { class: "panel-sub" }, t("The student's page opens for {student} (a demo student). A step can also be made there by hand: come back, and this page shows it.",
      { student: example.student })));
}

function drawNow(example, shown) {
  const box = $("#flowNow");
  if (!shown) {
    box.replaceChildren(...[
      h("h2", {}, t("Before the first step")),
      h("p", { class: "section-note" }, t("{student} is going to send this request. It has to reach {department}.",
        { student: example.student, department: departmentName(example.department) })),
      requestText(example),
      example.manualCheck ? h("p", { class: "section-note" },
        t("The AI is not sure about this text, so a person of {department} checks it first.",
          { department: departmentName(example.checkedBy) })) : null].filter(Boolean));
    return;
  }
  const step = example.steps[shown - 1].key;
  box.replaceChildren(...[
    h("div", { class: "code-row" },
      h("span", { class: "code" }, example.request.trackingCode), statusChip(example.request.status)),
    h("p", { class: "flow-count" }, t("Step {n} of {all}", { n: shown, all: example.steps.length }),
      shown === example.steps.length ? ` · ${t("all steps are done")}` : ""),
    h("h2", {}, STEP_TITLES[step]),
    h("p", { class: "section-note" }, stepText(step, example)),
    evidence(step, example),
    // the department joins at step 3: before that only the student and the AI have the request
    shown >= 3 ? sidesTable(example) : null,
    shown >= 3 ? pageLinks(example) : null].flat().filter(Boolean));
}

function drawWay() {
  const example = current();
  const shown = Math.min(state.shown[example.key] || 0, example.behind);
  drawExamples();
  $("#flowSteps").replaceChildren(...example.steps.map((step, index) => stepLine(step, index + 1, shown)));
  nextButton.disabled = shown === example.steps.length;
  againButton.disabled = !example.behind;
  drawNow(example, shown);
}

// A new state of an example from the server; `shown` = how many steps to show while only the
// first three have happened.
function putExample(example, shown) {
  state.examples = state.examples.map((old) => (old.key === example.key ? example : old));
  state.shown[example.key] = example.behind > AT_ONCE ? example.behind : Math.min(shown, example.behind);
}

// Sends what a button does and shows the new state of the example.
async function change(path, body, shown) {
  state.actions += 1;
  nextButton.disabled = againButton.disabled = true;
  try {
    putExample(await api(`/api/check/examples/${path}`, { method: "POST", body }), shown);
  } catch (error) {
    showError(error.message);
  }
  state.actions += 1;
}

async function showNextStep() {
  const example = current();
  const { key, behind } = example;
  const shown = Math.min(state.shown[key] || 0, behind);
  showError("");
  if (shown < behind) putExample(example, shown + 1);
  else await change(`${key}/next`, { behind }, shown + 1);    // all is on the screen: the next step has to happen
  drawWay();
  nextButton.focus({ preventScroll: true });
}

async function startAgain() {
  showError("");
  await change(`${state.example}/start-again`, undefined, 0);
  drawWay();
  nextButton.focus({ preventScroll: true });
}

// Back from the student's page or the queue: show the steps that were made there by hand.
// When a button was pressed meanwhile, its answer is newer than this one: null, nothing changes.
async function refreshExamples() {
  const before = state.actions;
  const data = await api("/api/check");
  if (state.actions !== before) return null;
  data.examples.forEach((example) => {
    const known = state.examples.find((old) => old.key === example.key);
    const shown = state.shown[example.key] || 0;
    const sawAll = !known || (known.behind > 0 && shown >= known.behind);
    if (!known) state.examples.push(example);
    putExample(example, sawAll ? example.behind : Math.max(shown, Math.min(1, example.behind)));
  });
  return data;
}

/* -------------------------------------------------- a defect and its fix */
function passedText(stage) {
  return h("span", { class: "check-cell" }, mark(stage.passed === stage.total),
    t("{passed} of {total}", { passed: formatNumber(stage.passed), total: formatNumber(stage.total) }));
}

function stageTable() {
  const { first, second } = state;
  const heads = first.defect ? [t("Stage"), t("With the defect"), t("After the fix")] : [t("Stage"), t("Checks passed")];
  return h("section", { class: "panel" },
    h("div", { class: "panel-head" }, h("h2", {}, t("Result by stage"))),
    h("div", { class: "table-scroll" }, h("table", { class: "data stages" },
      h("thead", {}, h("tr", {}, heads.map((head) => h("th", { scope: "col" }, head)))),
      h("tbody", {}, first.stages.map((stage, index) => h("tr", {},
        h("th", { scope: "row" }, STAGE_NAMES[stage.key]),
        h("td", {}, passedText(stage)),
        first.defect ? h("td", {}, second ? passedText(second.stages[index]) : "–") : null))))));
}

// The defect the way it is written into docs/defect-log.md: where, expected, actual, severity.
function defectRecord() {
  const { first, second } = state;
  const line = first.failed[0];
  const fixed = second && !second.failed.length;
  const rows = [
    [t("Defect"), first.defect ? DEFECT_NAMES[first.defect] : t("found by the check")],
    [t("Severity"), first.severity || t("to be decided by the team")],
    [t("Stage"), STAGE_NAMES[line.stage]],
    [t("Request"), line.subject || (line.about ? departmentByKey(line.about) : "–")],
    [t("What was checked"), (CHECKS[line.check] || [line.check])[0]],
    [t("Expected"), valueText(line.check, line.expected)],
    [t("Actual"), valueText(line.check, line.actual)],
    [t("Failed checks"), formatNumber(first.failed.length)],
  ];
  return h("section", { class: "panel" },
    h("div", { class: "panel-head" }, h("h2", {}, t("Defect record")),
      fixed ? chip(t("Fixed, checked again"), "chip-resolved") : chip(t("Not fixed yet"), "chip-alert")),
    h("dl", { class: "facts" }, rows.flatMap(([name, value]) => [h("dt", {}, name), h("dd", {}, value)])));
}

function resultNote() {
  const { first, second } = state;
  const values = { failed: formatNumber(first.failed.length), total: formatNumber(first.total) };
  if (!first.failed.length) {
    return first.defect
      ? { ok: false, text: t("The check did not find the training defect.") }
      : { ok: true, text: t("All checks passed: {total} of {total}. The system works from start to end.", values) };
  }
  if (!second) {
    const stage = STAGE_NAMES[first.failed[0].stage];
    return { ok: false, text: first.defect
      ? t("The check found the defect. Stage: {stage}. Failed checks: {failed} of {total}.", { ...values, stage })
      : t("This is a real defect. Stage: {stage}. Failed checks: {failed} of {total}. Write it into docs/defect-log.md.", { ...values, stage }) };
  }
  const before = first.results;
  const after = second.results;
  const count = (wanted) => formatNumber(Object.keys(before).filter(wanted).length);
  if (second.failed.length) {
    return { ok: false, text: t("Not everything passes after the fix. Failed checks: {failed} of {total}.",
      { failed: formatNumber(second.failed.length), total: formatNumber(second.total) }) };
  }
  return { ok: true, text: t("The defect is fixed. Failed before, pass now: {fixed}. Passed before, still pass: {kept}. Nothing else is broken.",
    { fixed: count((id) => !before[id] && after[id]), kept: count((id) => before[id] && after[id]) }) };
}

function drawResult() {
  const box = $("#checkResult");
  fixButton.disabled = !state.first || !state.first.defect || !state.first.failed.length || Boolean(state.second);
  if (!state.first) {
    box.replaceChildren();
    return;
  }
  const note = resultNote();
  box.replaceChildren(
    h("p", { class: `banner ${note.ok ? "good" : ""}`.trim() }, note.text),
    h("div", { class: "grid-2" }, stageTable(), state.first.failed.length ? defectRecord() : null));
}

// defect = the key of a training defect, or "" for the site as it is
async function runCheck(defect, isSecond) {
  showError("");
  runButton.disabled = fixButton.disabled = true;
  try {
    const result = await api("/api/check/run", { method: "POST", body: { defect: defect || null } });
    if (isSecond) state.second = result;
    else [state.first, state.second] = [result, null];
  } catch (error) {
    showError(error.message);
  }
  runButton.disabled = false;
  drawResult();
}

/* -------------------------------------------------------------------- start */
// The open tab and example stay in the address (#portal, #defect), so a reload keeps them.
function rememberPlace(place) {
  window.history.replaceState(null, "", `#${place}`);
}

function showTab(tab) {
  document.querySelectorAll("#checkTabs button").forEach((button) =>
    button.setAttribute("aria-pressed", String(button.dataset.tab === tab)));
  $("#wayTab").hidden = tab !== "way";
  $("#defectTab").hidden = tab !== "defect";
}

async function start() {
  state.me = await initStaffPage("check");
  if (!state.me) return;
  if (!state.me.isAdmin) {
    window.location.href = "/dashboard.html";       // the server refuses this page to others anyway
    return;
  }
  const data = await refreshExamples();
  const place = window.location.hash.slice(1);
  state.example = state.examples.some((example) => example.key === place) ? place : state.examples[0].key;

  $("#checkNote").textContent = t("The check sends {n} requests in three languages through every stage, one of them with a manual check. It works in a temporary copy, so nothing changes on the site. The training defect is put only into this copy.",
    { n: formatNumber(data.requests) });
  defectSelect.append(h("option", { value: "" }, t("No defect: check the site as it is")),
    ...data.defects.map((defect) => h("option", { value: defect }, DEFECT_NAMES[defect])));
  defectSelect.value = data.defects[0];
  if (data.realDefects) {
    $("#realDefects").textContent = t("The real defects of the project are recorded in the same way in docs/defect-log.md: {found} found, {fixed} fixed.",
      { found: formatNumber(data.realDefects.found), fixed: formatNumber(data.realDefects.fixed) });
    $("#realDefects").hidden = false;
  }

  document.querySelectorAll("#checkTabs button").forEach((button) => button.addEventListener("click", () => {
    showTab(button.dataset.tab);
    rememberPlace(button.dataset.tab === "way" ? state.example : "defect");
  }));
  nextButton.addEventListener("click", showNextStep);
  againButton.addEventListener("click", startAgain);
  runButton.addEventListener("click", () => runCheck(defectSelect.value, false));
  fixButton.addEventListener("click", () => runCheck("", true));
  defectSelect.addEventListener("change", () => {
    [state.first, state.second] = [null, null];      // the old result belongs to another defect
    drawResult();
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) return;
    refreshExamples().then((fresh) => fresh && drawWay()).catch((error) => showError(error.message));
  });
  drawWay();
  showTab(place === "defect" ? "defect" : "way");
}

start().catch((error) => showError(error.message));
