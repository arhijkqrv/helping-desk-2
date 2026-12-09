// Tracking page: status of a request, conversation with the desk, rating and reopening.
"use strict";

const trackForm = $("#trackForm");
const codeInput = $("#codeInput");
const trackMessage = $("#trackMessage");
const resultBox = $("#result");

let currentCode = null;     // the request on the screen; null: nothing to refresh
let lookups = 0;            // grows with each code the student opens and each answer of a button
let refreshing = false;     // the page asks for news by itself (keepFresh in public/common.js)
let live = false;           // the conversation is open: news every few seconds
let newPace = () => {};     // the conversation was opened or closed
let lastSnapshot = "";      // what is on the screen now, to skip needless redraws
let shownMessages = "";     // the messages on the screen, also while the student is writing
let chosenRating = 0;
let reopenOpen = false;
let replyFiles = [];        // files chosen under the message: kept while the page redraws

function stepper(status) {
  const reached = { "New": 1, "In Progress": 2, "Waiting for student": 2, "Resolved": 3 }[status] || 1;
  return h("div", { class: "stepper", role: "img", "aria-label": t("Status: {status}", { status: statusName(status) }) },
    [t("Received"), t("In progress"), statusName("Resolved")].map((label, index) =>
      h("div", { class: `step ${index < reached ? "done" : ""}`.trim() }, label)));
}

// Do not redraw the page while the student is writing something.
function userIsTyping() {
  if (replyFiles.length) return true;                 // chosen files are not sent yet
  const active = document.activeElement;
  if (active && resultBox.contains(active) && active.tagName === "TEXTAREA") return true;
  return [...resultBox.querySelectorAll("textarea")].some((box) => box.value.trim());
}

/* Send something to the server and show the fresh state of the request. */
async function act(path, body, messageNode, button) {
  messageNode.textContent = "";
  button.disabled = true;
  try {
    const request = await api(`/api/track/${encodeURIComponent(currentCode)}/${path}`, { method: "POST", body });
    lookups += 1;                   // a refresh asked before this answer is older than it
    reopenOpen = false;
    render(request, true);
  } catch (error) {
    messageNode.textContent = error.message;
    button.disabled = false;
  }
}

/* The text first, then the files: the desk gets one email for the whole answer. A file that
   could not be sent stays chosen, with the reason under the form. */
async function sendReply(text) {
  const code = encodeURIComponent(currentCode);
  $("#replyMessage").textContent = "";
  $("#replySend").disabled = true;
  let textSent = false;
  try {
    if (text) {
      const request = await api(`/api/track/${code}/messages`, { method: "POST", body: { body: text } });
      lookups += 1;                 // a refresh asked before this answer is older than it
      render(request, true);
      textSent = true;
    }
    const request = await uploadFiles(`/api/track/${code}/files`, replyFiles, textSent);
    if (request) {
      lookups += 1;
      render(request, true);
    }
  } catch (error) {
    if (!textSent && text) $("#replyText").value = text;      // nothing was sent: give the text back
    $("#replyMessage").textContent = error.message;
    $("#replySend").disabled = false;
  }
}

function messageList(request) {
  return request.messages.length
    ? h("ol", { class: "conversation", id: "messageList" }, request.messages.map((message) =>
        messageBubble({ ...message, name: message.author === "student" ? t("You") : message.name },
          message.author === "student")))
    : h("p", { class: "note", id: "messageList" }, t("No messages yet. The answer of the desk will appear here."));
}

// The student is writing: only the new messages appear, the form and its text stay as they are.
// The rest of the page (status, history) follows when the message is sent.
function showNewMessages(request) {
  const messages = JSON.stringify(request.messages);
  const list = $("#messageList");
  if (!list || messages === shownMessages) return;
  shownMessages = messages;
  keepInPlace(() => list.replaceWith(messageList(request)));
}

function conversationBlock(request) {
  const list = messageList(request);

  let form = null;
  if (request.canReply) {
    const box = h("textarea", { id: "replyText", placeholder: t("Write a message to the desk..."), "aria-label": t("Your message") });
    const message = h("p", { id: "replyMessage", class: "form-message", role: "alert" });
    const button = h("button", { id: "replySend", class: "btn btn-primary", type: "submit" }, t("Send message"));
    form = h("form", { class: "reply-box", novalidate: true, onsubmit: (event) => {
      event.preventDefault();
      if (!box.value.trim() && !replyFiles.length) {
        message.textContent = t("Write a message or attach a file.");
        return;
      }
      const text = box.value.trim() ? box.value : "";
      box.value = "";     // so that the redraw is not blocked by "the student is typing"
      sendReply(text);
    } }, box, filePicker("replyFiles", replyFiles, request.fileLimitMb),
      h("div", { class: "reply-row" }, button), message);
  }
  return h("section", {}, h("h2", { class: "label" }, t("Conversation")), list, form);
}

function ratingBlock(request) {
  if (request.rating) {
    return h("div", { class: "rate-box" },
      h("strong", {}, t("Your rating:")), " ", stars(request.rating), " ",
      t("{rating} of 5. Thank you!", { rating: request.rating }));
  }
  if (!request.canRate) return null;

  const message = h("p", { class: "form-message", role: "alert" });
  const comment = h("textarea", { placeholder: t("Anything we should know? (optional)"), "aria-label": t("Comment") });
  const options = h("div", { class: "rate-options", role: "group", "aria-label": t("Rating from 1 to 5") },
    [1, 2, 3, 4, 5].map((value) => h("button", {
      type: "button", "aria-pressed": String(value === chosenRating), "aria-label": t("{rating} of 5", { rating: value }),
      onclick: (event) => {
        chosenRating = value;
        options.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b === event.currentTarget)));
      } }, String(value))));
  const button = h("button", { class: "btn btn-primary", type: "button", onclick: () => {
    if (!chosenRating) {
      message.textContent = t("Choose a rating from 1 to 5.");
      return;
    }
    const text = comment.value;
    comment.value = "";
    act("rating", { rating: chosenRating, comment: text }, message, button).then(() => {
      if (message.textContent) comment.value = text;
    });
  } }, t("Send rating"));
  return h("div", { class: "rate-box" },
    h("strong", {}, t("How was our answer?")),
    options,
    h("div", { class: "rate-scale" }, h("span", {}, t("1 = bad")), h("span", {}, t("5 = excellent"))),
    h("div", { class: "reply-box" }, comment, h("div", { class: "reply-row" }, button), message));
}

function reopenBlock(request) {
  if (!request.canReopen) return null;
  if (!reopenOpen) {
    return h("div", { class: "rate-box" },
      h("button", { class: "btn btn-secondary", type: "button", onclick: () => {
        reopenOpen = true;
        lastSnapshot = "";
        lookup(currentCode, true);
      } }, t("The problem is not solved")),
      h("p", { class: "note" }, tn("You can reopen the request within {n} day after it was closed.",
        "You can reopen the request within {n} days after it was closed.", request.reopenWindowDays)));
  }
  const box = h("textarea", { placeholder: t("What is still wrong?"), "aria-label": t("What is still wrong") });
  const message = h("p", { class: "form-message", role: "alert" });
  const button = h("button", { class: "btn btn-primary", type: "button", onclick: () => {
    if (!box.value.trim()) {
      message.textContent = t("Please tell us what is still wrong.");
      return;
    }
    const text = box.value;
    box.value = "";
    act("reopen", { body: text }, message, button).then(() => {
      if (message.textContent) box.value = text;
    });
  } }, t("Reopen request"));
  return h("div", { class: "rate-box" },
    h("strong", {}, t("Tell us what is still wrong")),
    h("div", { class: "reply-box" }, box, h("div", { class: "reply-row" }, button), message));
}

function render(request, force) {
  const snapshot = JSON.stringify(request) + reopenOpen;
  if (live !== request.canReply) {
    live = request.canReply;
    newPace();
  }
  if (!force && snapshot === lastSnapshot) return;
  if (!force && userIsTyping()) {
    showNewMessages(request);
    return;
  }
  lastSnapshot = snapshot;
  shownMessages = JSON.stringify(request.messages);

  const resolved = request.status === "Resolved";
  const late = !resolved && !request.waitingForStudent && new Date(request.dueAt) < new Date();
  let expected = [t("by {date}", { date: formatDateTime(request.dueAt) }),
    deadlineNote(request) ? h("span", { class: "fact-note" }, deadlineNote(request)) : null];
  if (resolved) expected = t("resolved {date}", { date: formatDateTime(request.resolvedAt) });
  else if (request.unclear && request.waitingForStudent) expected = t("after you describe the problem below");
  else if (request.waitingForStudent) expected = t("as soon as you answer the question below");
  else if (late) expected = t("was due {date} — the desk has been reminded", { date: formatDateTime(request.dueAt) });
  const department = departmentName(request.departmentLabel);
  let handledBy = request.needsReview
    ? t("{department} (checking which department should handle it)", { department })
    : department;
  if (request.unclear) handledBy = t("{department} (we could not understand the description yet)", { department });

  resultBox.replaceChildren(...[
    h("div", { class: "info-box" },
      h("div", { class: "code-row" },
        h("span", { class: "code" }, request.trackingCode), statusChip(request.status)),
      h("h2", { class: "request-subject" }, request.subject),
      stepper(request.status),
      // the student sees when the answer comes, not the internal priority: "Low" reads as "you do not matter"
      h("dl", { class: "facts" },
        h("dt", {}, t("Handled by")), h("dd", {}, handledBy),
        h("dt", {}, t("Sent")), h("dd", {}, formatDateTime(request.createdAt)),
        h("dt", {}, resolved ? t("Answered") : t("Expected answer")), h("dd", {}, expected)),
      h("div", { class: "problem-quote" }, request.problem),
      request.details ? h("div", { class: "details-line" }, h("strong", {}, t("Additional details:")), " ", request.details) : null),
    request.waitingForStudent && request.unclear
      ? h("p", { class: "banner info" },
        t("We could not understand the description. Please describe the problem in a few words below: what happened, where and since when."))
      : null,
    request.waitingForStudent && !request.unclear
      ? h("p", { class: "banner info" }, t("{department} asked you a question. Please answer below.", { department }))
      : null,
    conversationBlock(request),
    resolved ? ratingBlock(request) : null,
    resolved ? reopenBlock(request) : null,
    h("h2", { class: "label" }, t("History")),
    h("ol", { class: "timeline" }, request.events.map((event) =>
      h("li", {}, event.message, h("time", { datetime: event.at }, formatDateTime(event.at))))),
  ].filter(Boolean));
  resultBox.hidden = false;
}

// quiet: a refresh of the request on the screen. It never hides what the student asked for:
// an answer that comes after a newer question, or after the answer of a button, is ignored.
async function lookup(code, quiet) {
  const asked = quiet ? lookups : ++lookups;
  if (!quiet) trackMessage.textContent = "";
  try {
    const request = await api(`/api/track/${encodeURIComponent(code)}`);
    if (asked !== lookups || (quiet && request.trackingCode !== currentCode)) return;
    if (currentCode !== request.trackingCode) {
      currentCode = request.trackingCode;     // a different request: forget the old drafts
      chosenRating = 0;
      reopenOpen = false;
      replyFiles = [];
      lastSnapshot = "";
    }
    const firstLook = !quiet;
    render(request, !quiet);
    if (firstLook) initStudentNav();       // the answers on this page are not new any more
    if (!refreshing) {
      refreshing = true;
      newPace = keepFresh(() => currentCode && lookup(currentCode, true), () => live);
    }
  } catch (error) {
    if (quiet || asked !== lookups) return;      // keep the last good picture on a background refresh
    currentCode = null;                  // the request on the screen is gone: nothing to refresh
    live = false;
    if (error.status === 401) {          // a request of a student account: sign in first, then come back
      window.location.href = `/student-login.html?next=${encodeURIComponent(`/track.html?code=${code}`)}`;
      return;
    }
    resultBox.hidden = true;
    showSearch(true);                    // so that another ID can be typed
    trackMessage.textContent = error.message;
  }
}

// The search by ID is for a code typed by hand. A request opened from "My requests" or from a
// link comes first on the page, without the search above it (defect D-04).
function showSearch(visible) {
  for (const part of [trackForm, $("#trackIntro"), $("#trackIcon")]) part.hidden = !visible;
}

trackForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const code = codeInput.value.trim();
  if (!code) {
    trackMessage.textContent = t("Please enter your tracking code.");
    return;
  }
  lookup(code, false);
});

initStudentNav();
const fromLink = new URLSearchParams(window.location.search).get("code");
if (fromLink) {
  showSearch(false);
  codeInput.value = fromLink;
  lookup(fromLink, false);
}
