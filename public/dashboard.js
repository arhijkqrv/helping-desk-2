// Desk dashboard: the request queue of a department (or of everybody, for the admin),
// with the conversation, ready answers and status changes. The server filters, orders and
// counts the queue and sends one page of it (app/desk_queue.py).
"use strict";

const REFRESH_SECONDS = 20;
const SEARCH_DELAY_MS = 300;              // ask the server when the typing stops for a moment
const ORDER_KEY = "dashboardOrder";       // the chosen order is remembered in this browser

// The "Status" menu: the lists of daily work, then the plain statuses. Its numbers count the
// whole queue, whatever the other filters are.
const WORK_LISTS = {
  active: t("Open requests"),
  mine: t("Assigned to me"),
  free: t("Nobody's yet"),
  replied: t("Student replied"),
  urgent: t("Urgent"),
  overdue: t("Overdue"),
  review: t("Waiting for review"),
  unclear: t("Unclear text"),
};
const STATUS_LISTS = {
  new: t("New"),
  progress: t("In progress"),
  waiting: t("Waiting for student"),
  resolved: t("Resolved"),
  all: t("All requests"),
};
const STATUS_FILTERS = { ...WORK_LISTS, ...STATUS_LISTS };

// The counters above the queue: one press opens that list. Red numbers need attention.
const COUNTERS = [
  ["active", t("Open")], ["mine", t("Assigned to me")], ["free", t("Nobody's yet")],
  ["replied", t("Student replied"), true], ["urgent", t("Urgent"), true], ["overdue", t("Overdue"), true],
  ["review", t("Waiting for review")], ["resolved", t("Resolved")],
];

// The "Order" menu.
const ORDERS = {
  urgent: t("Most urgent first"),
  newest: t("Newest first"),
  oldest: t("Oldest first"),
  deadline: t("Nearest deadline first"),
};

const state = {
  me: null,
  requests: [],                // the requests of the page on the screen
  summary: null,
  counts: {},                  // status menu key -> number of requests
  page: 1,
  pages: 1,
  total: 0,                    // requests that match the filters, on all pages
  loads: 0,                    // number of the latest question to the server: older answers are ignored
  templates: [],
  faq: [],                     // published FAQ answers, offered as ready answers
  team: [],                    // colleagues a request can be given to
  status: "active",            // a key of STATUS_FILTERS
  order: "urgent",             // a key of ORDERS
  priority: "",
  owner: "",                   // "" = anybody | mine | free (nobody owns it yet)
  department: "",
  search: "",
  openHistory: new Set(),      // ids of cards with the history opened
  events: new Map(),           // id -> loaded history
  openConversation: new Set(), // ids of cards with the conversation opened
  openMore: new Set(),         // ids of cards with "More" opened
  messages: new Map(),         // id -> loaded conversation
  talks: 0,                    // grows when this page gets a conversation: an older refresh is ignored
  drafts: new Map(),           // id -> answer being written, kept across redraws
  snapshot: "",                // last data drawn, to skip needless redraws
};

const listBox = $("#requests");
const errorBox = $("#pageError");

/* ------------------------------------------------------------------ loading */
// The page of the queue on the screen, with the chosen filters and order.
function queueAddress() {
  const params = new URLSearchParams({ status: state.status, order: state.order, page: String(state.page) });
  if (state.priority) params.set("priority", state.priority);
  if (state.owner) params.set("owner", state.owner);
  if (state.department) params.set("department", state.department);
  if (state.search.trim()) params.set("q", state.search.trim());
  return `/api/department/requests?${params}`;
}

// true when the list was drawn again
async function load(quiet) {
  const question = ++state.loads;
  let data;
  try {
    data = await api(queueAddress());
  } catch (error) {
    if (error.status === 401) {
      window.location.href = "/department-login.html";
      return false;
    }
    // never show an empty queue because of an error: keep the list and say what happened
    errorBox.textContent = t("Could not refresh the list: {error}", { error: error.message });
    errorBox.hidden = false;
    return false;
  }
  if (question !== state.loads) return false;    // the filters changed meanwhile: a newer answer is coming
  errorBox.hidden = true;
  const snapshot = JSON.stringify(data);
  if (quiet && snapshot === state.snapshot) return false;
  state.snapshot = snapshot;
  state.requests = data.requests;
  state.summary = data.summary;
  state.counts = data.counts;
  state.team = data.team;
  state.page = data.page;
  state.pages = data.pages;
  state.total = data.total;
  drawHead();
  drawList();
  return true;
}

// A filter or the order changed: the queue starts again from its first page.
function showFirstPage() {
  state.page = 1;
  load(false);
}

async function showPage(page) {
  state.page = page;
  await load(false);
  listBox.scrollIntoView({ block: "start" });
}

function showError(message) {
  errorBox.textContent = message;
  errorBox.hidden = false;
}

/* --------------------------------------------------------------------- head */
function drawHead() {
  const { me, summary } = state;
  $("#scopeText").textContent = me.isAdmin
    ? t("Showing the requests of all departments")
    : t("Showing requests assigned to {department}",
      { department: departmentName(me.departmentLabels[me.department] || me.department) });

  const pill = $("#queuePill");
  pill.hidden = false;
  pill.className = `pill ${summary.open ? "pill-alert" : "pill-clear"}`;
  pill.textContent = summary.open === 0 ? t("All clear")
    : tn("{n} student requesting help", "{n} students requesting help", summary.open);

  $("#counters").replaceChildren(...COUNTERS.map(([key, label, attention]) => {
    const count = state.counts[key] || 0;
    return h("button", { class: `counter ${attention && count ? "attention" : ""}`.trim(), type: "button",
      "aria-pressed": String(state.status === key), onclick: () => showList(key) },
    label, h("strong", {}, formatNumber(count)));
  }));
  drawStatusMenu();
}

// A counter shows its own list: the other filters start again from "any".
function showList(key) {
  state.status = key;
  state.priority = state.owner = state.department = "";
  $("#statusFilter").value = key;
  $("#priorityFilter").value = $("#ownerFilter").value = $("#departmentFilter").value = "";
  showFirstPage();
}

// "Open requests (12)": the numbers follow the whole queue, whatever the other filters are.
function drawStatusMenu() {
  for (const option of $("#statusFilter").options) {
    const text = `${STATUS_FILTERS[option.value]} (${state.counts[option.value] || 0})`;
    if (option.textContent !== text) option.textContent = text;
  }
}

/* --------------------------------------------------------------------- list */
function drawList() {
  drawPager();
  if (!state.requests.length) {
    const nothingAtAll = state.status === "active" && !state.priority && !state.owner
      && !state.department && !state.search;
    listBox.replaceChildren(h("div", { class: "empty" },
      nothingAtAll ? t("No requests at the moment.") : t("No requests match these filters.")));
    return;
  }
  listBox.replaceChildren(...state.requests.map(requestCard));
}

// "← Previous · Page 2 of 7 · 163 requests · Next →" under the list, when one page is not enough.
function drawPager() {
  const pager = $("#pager");
  pager.hidden = state.pages <= 1;
  if (pager.hidden) return;
  pager.replaceChildren(
    h("button", { class: "btn btn-quiet btn-small", type: "button", disabled: state.page <= 1,
      onclick: () => showPage(state.page - 1) }, t("← Previous")),
    h("span", { class: "pager-text" }, t("Page {page} of {pages}", { page: state.page, pages: state.pages }),
      " · ", tn("{n} request", "{n} requests", state.total)),
    h("button", { class: "btn btn-quiet btn-small", type: "button", disabled: state.page >= state.pages,
      onclick: () => showPage(state.page + 1) }, t("Next →")));
}

function dueText(r) {
  const hoursLeft = (new Date(r.dueAt) - Date.now()) / 3600000;
  if (r.status === "Resolved") {
    const took = (new Date(r.resolvedAt) - new Date(r.createdAt)) / 3600000;
    const values = { date: formatDateTime(r.resolvedAt), took: formatDuration(took) };
    return { text: r.resolvedAt > r.dueAt ? t("Resolved {date} · took {took} (after the deadline)", values)
      : t("Resolved {date} · took {took}", values), late: false };
  }
  if (r.status === state.me.waitingStatus && r.unclear) {
    const closes = new Date(new Date(r.waitingSince).getTime() + state.me.autoCloseHours * 3600000).toISOString();
    return { text: t("Waiting for the student's explanation · closes by itself {date} without an answer",
      { date: formatDateTime(closes) }), late: false };
  }
  if (r.status === state.me.waitingStatus) {
    return { text: t("Waiting for the student since {date} · the deadline clock is stopped",
      { date: formatDateTime(r.waitingSince) }), late: false };
  }
  if (r.overdue) {
    const by = { time: formatDuration(hoursLeft) };
    return { text: r.escalatedAt ? t("Overdue by {time} · escalated to admin", by) : t("Overdue by {time}", by), late: true };
  }
  return { text: t("Answer due in {time} ({date})", { time: formatDuration(hoursLeft), date: formatDateTime(r.dueAt) }),
    late: false };
}

function aiNote(r) {
  if (r.unclear) {
    return h("div", { class: "ai-note" }, h("strong", {}, t("AI:")), " ",
      t("not used, the text does not look like real words (its guess was {category}, {confidence})",
        { category: categoryName(r.ai.category), confidence: percent(r.ai.confidence) }));
  }
  const parts = [h("strong", {}, t("AI:")), " ", t("{category} · {priority} · {confidence} confident", {
    category: categoryName(r.ai.category), priority: priorityName(r.ai.priority), confidence: percent(r.ai.confidence) })];
  if (r.ai.source === "llm") parts.push(" · ", t("second opinion by LLM"));
  if (r.ai.category !== r.category || r.ai.priority !== r.priority) parts.push(" · ", t("changed by staff"));
  const note = h("div", { class: "ai-note" }, parts);
  if (r.ai.signals.length) {
    note.append(h("div", {}, h("strong", {}, t("Why this priority:")), " ", r.ai.signals.map(signalName).join(", ")));
  }
  if (r.ai.keywords.length) note.append(h("div", {}, h("strong", {}, t("Key words:")), " ", r.ai.keywords.join(", ")));
  return note;
}

function requestCard(r) {
  const me = state.me;
  const resolved = r.status === "Resolved";
  const waiting = r.status === me.waitingStatus;
  const due = dueText(r);
  const classes = ["request-card", `p-${r.priority.toLowerCase()}`,
    r.overdue ? "is-overdue" : "", resolved ? "is-resolved" : ""].filter(Boolean).join(" ");

  // One main action, the one this request needs now; the rarer ones wait under "More ▾".
  const action = (label, kind, body) => h("button", { class: `btn ${kind} btn-small`, type: "button",
    onclick: () => change(r, body) }, label);
  const takeIt = () => h("button", { class: "btn btn-secondary btn-small", type: "button",
    onclick: () => assign(r, me.id) }, t("Take it"));
  const steps = [];
  if (resolved) steps.push(action(t("Reopen"), "btn-quiet", { status: "In Progress" }));
  else {
    if (!r.assigneeId) steps.push(takeIt());
    if (r.status === "New") steps.push(action(t("Start working"), "btn-secondary", { status: "In Progress" }));
    if (waiting) steps.push(action(t("Continue without waiting"), "btn-secondary", { status: "In Progress" }));
    steps.push(action(t("✓ Mark as helped"), "btn-success", { status: "Resolved" }));
  }
  const [mainAction, ...otherSteps] = steps;

  const moveSelect = h("select", { "aria-label": t("Move request {id} to another department", { id: r.id }),
    onchange: (event) => event.target.value && change(r, { department: event.target.value }) },
    h("option", { value: "" }, t("Move to...")),
    me.departments.filter((name) => name !== r.department)
      .map((name) => h("option", { value: name }, departmentName(me.departmentLabels[name] || name))));
  const prioritySelect = h("select", { "aria-label": t("Priority of request {id}", { id: r.id }),
    onchange: (event) => change(r, { priority: event.target.value }) },
    me.priorities.map((name) => h("option", { value: name, selected: name === r.priority },
      t("Priority: {priority}", { priority: priorityName(name) }))));
  // who owns the request: a colleague of its department, me, or nobody yet
  const people = state.team.filter((person) => person.department === r.department || person.id === me.id);
  if (r.assigneeId && !people.some((person) => person.id === r.assigneeId)) {
    people.push({ id: r.assigneeId, name: r.assigneeName });        // an admin, or somebody who moved on
  }
  const ownerSelect = h("select", { "aria-label": t("Owner of request {id}", { id: r.id }),
    onchange: (event) => assign(r, event.target.value ? Number(event.target.value) : null) },
    h("option", { value: "", selected: !r.assigneeId }, t("Assigned to: nobody")),
    people.map((person) => h("option", { value: person.id, selected: person.id === r.assigneeId },
      person.id === me.id ? t("Assigned to: me") : t("Assigned to: {name}", { name: person.name }))));
  const talkButton = h("button", { class: "btn btn-secondary btn-small", type: "button",
    "aria-expanded": String(state.openConversation.has(r.id)), onclick: () => toggleConversation(r.id) },
    t("Conversation ({n})", { n: r.messageCount }));
  const historyButton = h("button", { class: "btn btn-quiet btn-small", type: "button",
    "aria-expanded": String(state.openHistory.has(r.id)), onclick: () => toggleHistory(r.id) }, t("History"));
  const more = h("details", { class: "more", open: state.openMore.has(r.id) },
    h("summary", { class: "btn btn-quiet btn-small" }, t("More ▾")),
    h("div", { class: "more-panel" }, otherSteps, ownerSelect, moveSelect, prioritySelect, historyButton));
  more.addEventListener("toggle", () => {
    if (more.open) state.openMore.add(r.id);
    else state.openMore.delete(r.id);
  });
  const actions = h("div", { class: "actions" }, mainAction, talkButton, more);

  let review = null;
  if (r.unclear) {
    review = h("div", { class: "review-banner unclear-banner" }, h("span", {}, waiting
      ? t("We could not understand this text. The student was asked to describe the problem; the AI will route the request when the answer comes.")
      : t("The student's answer could not be understood either. Please read the conversation and decide: move the request, answer the student or close it.")));
  } else if (r.needsReview) {
    const target = me.departments.includes(r.ai.category) ? r.ai.category : r.department;
    const department = departmentName(me.departmentLabels[target] || target);
    review = h("div", { class: "review-banner" },
      h("span", {}, t("The AI was not sure ({confidence} confident). Its best guess: {category}.",
        { confidence: percent(r.ai.confidence), category: categoryName(r.ai.category) })),
      h("button", { class: "btn btn-quiet btn-small", type: "button",
        onclick: () => change(r, { department: target }) },
        target === r.department ? t("Keep in {department}", { department }) : t("Send to {department}", { department })));
  }

  const meta = [`#${r.id}`, r.name, r.studentEmail || t("email removed"), t("sent {time}", { time: timeAgo(r.createdAt) })];
  if (me.isAdmin) meta.push(departmentName(r.departmentLabel));
  if (!r.assigneeId) meta.push(t("no owner yet"));
  else meta.push(r.assigneeId === me.id ? t("owner: me") : t("owner: {name}", { name: r.assigneeName }));

  const card = h("article", { class: classes, "data-id": r.id },
    h("div", { class: "request-top" },
      h("div", {},
        h("div", { class: "request-title" }, r.title),
        h("div", { class: "meta" }, meta.join(" · "))),
      statusChip(r.status)),
    h("div", { class: "problem" }, r.problem,
      r.clarification ? h("div", { class: "details-line" },
        h("strong", {}, t("The student's explanation:")), " ", r.clarification) : null,
      r.details ? h("div", { class: "details-line" }, h("strong", {}, t("Additional details:")), " ", r.details) : null),
    h("div", { class: "ai-row" },
      r.awaitingStaff ? chip(t("Student replied"), "chip-alert") : null,
      r.reopenedCount ? chip(t("Reopened by student"), "chip-alert") : null,
      r.unclear ? null : chip(categoryName(r.category), "chip-purple"),
      r.unclear ? null : priorityChip(r.priority),
      chip(workflowName(r.workflowLabel), r.unclear ? "chip-unclear" : "chip-outline"),
      chip(languageName(r.languageLabel), "chip-outline"),
      r.isDemo ? chip(t("demo data"), "chip-outline") : null),
    aiNote(r),
    r.ai.summary ? h("div", { class: "ai-summary" }, h("strong", {}, t("AI summary:")), " ", r.ai.summary) : null,
    r.rating ? h("div", { class: "rating-line" }, h("strong", {}, t("Student rating:")), " ", stars(r.rating), " ",
      t("{rating} of 5", { rating: r.rating }), r.ratingComment ? ` — “${r.ratingComment}”` : "") : null,
    review,
    h("div", { class: "request-foot" },
      h("div", { class: `due ${due.late ? "late" : ""}`.trim() }, due.text),
      actions));

  if (state.openConversation.has(r.id)) card.append(conversationPanel(r));
  if (state.openHistory.has(r.id)) card.append(historyBlock(r.id));
  return card;
}

/* ------------------------------------------------------------- conversation */
function fillTemplate(template, r) {
  return template.body
    .replaceAll("{name}", r.name)
    .replaceAll("{code}", r.trackingCode)
    .replaceAll("{department}", nameIn(template.language, "department", r.departmentLabel));
}

function messageList(r) {
  const messages = state.messages.get(r.id);
  // an answer that was sent to the student can be turned into an FAQ entry
  const bubble = (message) => {
    const node = messageBubble(message, message.author === "staff");
    if (message.author === "staff" && !message.internal && !message.file) {
      node.append(h("button", { class: "bubble-action", type: "button",
        onclick: () => saveAsFaq(r, message.body) }, t("Save as FAQ")));
    }
    return node;
  };
  const where = { "data-messages-of": r.id };
  return !messages ? h("p", { class: "meta", ...where }, t("Loading the conversation..."))
    : messages.length ? h("ol", { class: "conversation", ...where }, messages.map(bubble))
      : h("p", { class: "meta", ...where }, t("No messages yet. Write the first answer below."));
}

// Somebody writes an answer or chooses from a menu: only the messages of the open conversations
// are drawn again, the answer being written and the menus stay as they are.
function showNewMessages() {
  keepInPlace(() => {
    for (const r of state.requests) {
      const list = state.openConversation.has(r.id) && listBox.querySelector(`[data-messages-of="${r.id}"]`);
      if (list) list.replaceWith(messageList(r));
    }
  });
}

function conversationPanel(r) {
  const draft = state.drafts.get(r.id) || { text: "", internal: false, then: "", files: [] };
  const remember = () => state.drafts.set(r.id, draft);

  const list = messageList(r);
  if (r.anonymised) {
    return h("div", { class: "conversation-panel" }, h("p", { class: "meta" }, t("Personal data of this request was removed.")));
  }

  const box = h("textarea", { placeholder: t("Write an answer to the student..."), "aria-label": t("Answer to request {id}", { id: r.id }),
    oninput: (event) => { draft.text = event.target.value; remember(); } });
  box.value = draft.text;

  // ready answers: reply templates and FAQ answers; the ones in the language of the request come first
  const own = state.templates.filter((template) => template.language === r.language);
  const other = state.templates.filter((template) => template.language !== r.language);
  const answers = state.faq.filter((a) => a.language === r.language);
  const sameTopic = answers.filter((a) => a.category === r.category);
  const otherTopics = answers.filter((a) => a.category !== r.category);
  const option = (template) => h("option", { value: `t${template.id}` }, template.title);
  const faqOption = (a) => h("option", { value: `f${a.id}` }, a.question);
  const templateSelect = h("select", { "aria-label": t("Insert a ready answer"), onchange: (event) => {
    const value = event.target.value;
    const template = state.templates.find((item) => `t${item.id}` === value);
    const article = state.faq.find((a) => `f${a.id}` === value);
    const text = template ? fillTemplate(template, r) : (article ? article.answer : "");
    if (text) {
      box.value = text;
      draft.text = text;
      remember();
      box.focus();
    }
    event.target.value = "";
  } },
    h("option", { value: "" }, t("Insert a ready answer...")),
    own.length ? h("optgroup", { label: t("{language} (language of the request)", { language: languageName(r.languageLabel) }) },
      own.map(option)) : null,
    other.length ? h("optgroup", { label: t("Other languages") },
      other.map((template) => h("option", { value: `t${template.id}` },
        `${template.title} (${languageName(state.me.languages[template.language] || template.language)})`))) : null,
    sameTopic.length ? h("optgroup", { label: t("FAQ: {category}", { category: categoryName(r.category) }) },
      sameTopic.map(faqOption)) : null,
    otherTopics.length ? h("optgroup", { label: t("FAQ: other topics") }, otherTopics.map(faqOption)) : null);

  const thenSelect = h("select", { "aria-label": t("What happens after sending"), disabled: draft.internal,
    onchange: (event) => { draft.then = event.target.value; remember(); } },
    h("option", { value: "", selected: draft.then === "" }, t("After sending: keep the status")),
    h("option", { value: "wait", selected: draft.then === "wait" }, t("After sending: wait for the student's answer")),
    h("option", { value: "resolve", selected: draft.then === "resolve" }, t("After sending: mark as helped")));
  const internalBox = h("input", { type: "checkbox", id: `internal-${r.id}`, checked: draft.internal,
    onchange: (event) => { draft.internal = event.target.checked; thenSelect.disabled = draft.internal; remember(); } });
  const message = h("p", { class: "form-message", role: "alert" }, draft.error || "");
  const sendButton = h("button", { class: "btn btn-primary btn-small", type: "button",
    onclick: () => sendReply(r, draft, message, sendButton) }, t("Send"));

  return h("div", { class: "conversation-panel" },
    list,
    h("div", { class: "reply-box" },
      h("div", { class: "reply-row" }, templateSelect),
      box,
      filePicker(`files-${r.id}`, draft.files, state.me.fileLimitMb, remember),
      h("div", { class: "reply-row" },
        h("label", { class: "check-row", for: `internal-${r.id}` }, internalBox,
          h("span", {}, t("Internal note (the student will not see it)"))),
        h("span", { class: "spacer" }),
        thenSelect, sendButton),
      message));
}

// The FAQ editor opens in a new tab with the question and the answer filled in.
// The entry stays hidden from students until the editor has checked and published it.
function saveAsFaq(r, answer) {
  try {
    window.localStorage.setItem("faqDraft", JSON.stringify(
      { category: r.category, language: r.language, question: r.subject || r.problem, answer }));
  } catch {
    /* storage is switched off: the editor opens empty */
  }
  window.open("/faq-admin.html", "_blank", "noopener");
}

// The text first, then the files: the student gets one email for the whole answer.
// When only a part went out, the conversation shows it and the rest stays in the form.
async function sendReply(r, draft, message, button) {
  message.textContent = "";
  draft.error = "";
  if (!draft.text.trim() && !draft.files.length) {
    message.textContent = t("Write an answer or attach a file.");
    return;
  }
  button.disabled = true;
  const then = !draft.internal && draft.then ? draft.then : "";
  const filesBefore = draft.files.length;
  let textSent = false;
  try {
    if (draft.text.trim()) {
      const body = { body: draft.text, internal: draft.internal, ...(then ? { then } : {}) };
      const result = await api(`/api/department/requests/${r.id}/messages`, { method: "POST", body });
      state.talks += 1;
      state.messages.set(r.id, result.messages);
      draft.text = "";
      textSent = true;
    }
    const extra = { internal: draft.internal ? "1" : "0", ...(then ? { then } : {}) };
    const result = await uploadFiles(`/api/department/requests/${r.id}/files`, draft.files, textSent, extra);
    if (result) {
      state.talks += 1;
      state.messages.set(r.id, result.messages);
    }
    state.drafts.delete(r.id);
  } catch (error) {
    if (!textSent && draft.files.length === filesBefore) {     // nothing went out: all stays as it was
      message.textContent = error.message;
      button.disabled = false;
      return;
    }
    draft.error = error.message;                    // shown under the answer after the redraw
    state.drafts.set(r.id, draft);
    await loadMessages(r.id);
  }
  state.events.delete(r.id);
  await load(false);
  if (state.openHistory.has(r.id)) await loadHistory(r.id);
}

async function toggleConversation(id) {
  if (state.openConversation.has(id)) {
    state.openConversation.delete(id);
    drawList();
    newPace();
    return;
  }
  state.openConversation.add(id);
  drawList();
  await loadMessages(id);
  newPace();
}

async function loadMessages(id) {
  try {
    const messages = await api(`/api/department/requests/${id}/messages`);
    state.talks += 1;
    state.messages.set(id, messages);
    drawList();
  } catch (error) {
    state.openConversation.delete(id);
    showError(t("Could not load the conversation: {error}", { error: error.message }));
    drawList();
  }
}

/* ------------------------------------------------------------------ history */
function historyBlock(id) {
  const events = state.events.get(id);
  if (!events) return h("div", { class: "history" }, h("p", { class: "meta" }, t("Loading history...")));
  return h("div", { class: "history" },
    h("ol", { class: "timeline" }, events.map((event) =>
      h("li", { class: event.public ? "" : "internal" }, event.message,
        h("span", { class: "who" },
          `${formatDateTime(event.at)} · ${event.actor}` + (event.public ? "" : ` · ${t("not shown to the student")}`))))));
}

async function toggleHistory(id) {
  if (state.openHistory.has(id)) {
    state.openHistory.delete(id);
    drawList();
    return;
  }
  state.openHistory.add(id);
  drawList();
  await loadHistory(id);
}

async function loadHistory(id) {
  try {
    state.events.set(id, await api(`/api/department/requests/${id}/events`));
    drawList();
  } catch (error) {
    state.openHistory.delete(id);
    showError(t("Could not load the history: {error}", { error: error.message }));
    drawList();
  }
}

/* ------------------------------------------------------------------ changes */
async function change(request, body) {
  const card = listBox.querySelector(`[data-id="${request.id}"]`);
  if (card) card.querySelectorAll("button, select").forEach((control) => { control.disabled = true; });
  try {
    await api(`/api/department/requests/${request.id}`, { method: "PATCH", body });
  } catch (error) {
    showError(t("Could not save the change: {error}", { error: error.message }));
  }
  state.events.delete(request.id);
  await load(false);
  if (state.openHistory.has(request.id)) await loadHistory(request.id);
}

async function assign(request, staffId) {
  const card = listBox.querySelector(`[data-id="${request.id}"]`);
  if (card) card.querySelectorAll("button, select").forEach((control) => { control.disabled = true; });
  try {
    await api(`/api/department/requests/${request.id}/assign`, { method: "POST", body: { staffId } });
  } catch (error) {
    showError(t("Could not change the owner: {error}", { error: error.message }));
  }
  state.events.delete(request.id);
  await load(false);
  if (state.openHistory.has(request.id)) await loadHistory(request.id);
}

/* -------------------------------------------------------------------- start */
// Do not redraw the list while somebody chooses from a menu or writes an answer.
function isBusy() {
  const active = document.activeElement;
  return Boolean(active && listBox.contains(active) && ["SELECT", "TEXTAREA"].includes(active.tagName));
}

// true when an open conversation has something new
async function refreshOpenConversations() {
  let news = false;
  for (const id of [...state.openConversation]) {
    const talks = state.talks;
    let messages;
    try {
      messages = await api(`/api/department/requests/${id}/messages`);
    } catch {
      continue;                   // the next refresh will try again
    }
    // an answer was sent or the conversation closed meanwhile: what the page has is newer
    if (talks !== state.talks || !state.openConversation.has(id)) continue;
    if (JSON.stringify(messages) !== JSON.stringify(state.messages.get(id))) {
      state.messages.set(id, messages);
      news = true;
    }
  }
  return news;
}

// An open conversation: news every few seconds (keepFresh in public/common.js); the queue
// with its counters every REFRESH_SECONDS and when a conversation has something new.
let newPace = () => {};             // a conversation was opened or closed
function keepQueueFresh() {
  let queueAt = Date.now();
  newPace = keepFresh(async () => {
    const news = await refreshOpenConversations();
    if (isBusy()) {
      if (news) showNewMessages();
      return;
    }
    if (news || Date.now() - queueAt >= REFRESH_SECONDS * 1000) {
      queueAt = Date.now();
      if (!(await load(true)) && news && !isBusy()) drawList();
    }
  }, () => state.openConversation.size > 0);
}

async function start() {
  state.me = await initStaffPage("requests");
  if (!state.me) return;
  [state.templates, state.faq] = await Promise.all([
    api("/api/templates"),
    api("/api/faq").then((data) => data.articles),
  ]);

  const priorityFilter = $("#priorityFilter");
  [...state.me.priorities].reverse().forEach((name) => priorityFilter.append(h("option", { value: name }, priorityName(name))));
  priorityFilter.addEventListener("change", () => { state.priority = priorityFilter.value; showFirstPage(); });

  const ownerFilter = $("#ownerFilter");
  ownerFilter.addEventListener("change", () => { state.owner = ownerFilter.value; showFirstPage(); });

  const departmentFilter = $("#departmentFilter");
  if (state.me.isAdmin) {
    departmentFilter.hidden = false;
    state.me.departments.forEach((name) =>
      departmentFilter.append(h("option", { value: name }, departmentName(state.me.departmentLabels[name] || name))));
    departmentFilter.addEventListener("change", () => { state.department = departmentFilter.value; showFirstPage(); });
  }

  const statusFilter = $("#statusFilter");
  const options = (lists) => Object.entries(lists).map(([key, label]) => h("option", { value: key }, label));
  statusFilter.append(h("optgroup", { label: t("Lists") }, options(WORK_LISTS)),
    h("optgroup", { label: t("By status") }, options(STATUS_LISTS)));
  statusFilter.addEventListener("change", () => { state.status = statusFilter.value; showFirstPage(); });

  const sortOrder = $("#sortOrder");
  try {
    const saved = window.localStorage.getItem(ORDER_KEY);
    if (ORDERS[saved]) state.order = saved;
  } catch {
    /* storage is switched off: the usual order */
  }
  Object.entries(ORDERS).forEach(([key, label]) =>
    sortOrder.append(h("option", { value: key, selected: key === state.order }, label)));
  sortOrder.addEventListener("change", () => {
    state.order = sortOrder.value;
    try {
      window.localStorage.setItem(ORDER_KEY, state.order);
    } catch {
      /* the choice is simply not remembered */
    }
    showFirstPage();
  });
  // on a phone the rarer filters fold under one button, so the queue starts on the first screen
  const filtersToggle = $("#filtersToggle");
  filtersToggle.addEventListener("click", () => {
    filtersToggle.setAttribute("aria-expanded", String($("#filters").classList.toggle("filters-open")));
  });
  let searchTimer = null;
  $("#searchBox").addEventListener("input", (event) => {
    state.search = event.target.value;
    clearTimeout(searchTimer);
    searchTimer = setTimeout(showFirstPage, SEARCH_DELAY_MS);
  });
  $("#refreshBtn").addEventListener("click", async () => {
    await refreshOpenConversations();
    load(false);
  });

  // a link to one request, "?q=HD-7KQ2M-X9PRT": look for it in the whole queue and open it
  const wanted = new URLSearchParams(window.location.search).get("q");
  if (wanted) {
    state.search = $("#searchBox").value = wanted;
    state.status = statusFilter.value = "all";
  }
  await load(false);
  if (wanted && state.requests.length === 1) toggleConversation(state.requests[0].id);
  keepQueueFresh();
}

start().catch((error) => showError(error.message));
