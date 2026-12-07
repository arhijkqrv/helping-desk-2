// Student accounts (admins only): a temporary password, switch an account off or on.
"use strict";

const listBox = $("#studentList");
const errorBox = $("#pageError");
const passwordBox = $("#passwordBox");
const searchInput = $("#search");
const page = { students: [] };

function showError(message) {
  errorBox.textContent = message;
  errorBox.hidden = false;
}

// A temporary password is shown once, right after it was made. The server keeps only its hash.
function showPassword(student, password) {
  passwordBox.replaceChildren(
    h("div", {}, t("Temporary password for {name} ({email}):", { name: student.name, email: student.email })),
    h("code", {}, password),
    h("div", {}, t("Give it to the student in person. It is shown only once; the student chooses an own password at the next sign-in.")));
  passwordBox.hidden = false;
  passwordBox.scrollIntoView({ block: "nearest" });
}

function studentCard(student) {
  // "Switch off" is red, so that it never looks like a harmless button
  const button = (label, action, kind = "btn-quiet") => h("button", { class: `btn ${kind} btn-small`, type: "button",
    "aria-label": `${label}: ${student.name}`, onclick: action }, label);
  return h("article", { class: "template-item" },
    h("div", { class: "template-head" },
      h("div", { class: "ai-row" },
        h("strong", {}, student.name),
        student.active ? null : chip(t("switched off"), "chip-alert"),
        student.active && !student.canSignIn ? chip(t("demo: can not sign in"), "chip-high") : null,
        student.mustChangePassword ? chip(t("temporary password"), "chip-high") : null,
        student.emailConfirmed ? null : chip(t("email not confirmed"), "chip-high"),
        student.isDemo ? chip(t("demo"), "chip-outline") : null),
      h("div", { class: "actions" },
        button(t("Reset password"), () => resetPassword(student)),
        button(student.active ? t("Switch off") : t("Switch on"), () => setActive(student, !student.active),
          student.active ? "btn-danger" : "btn-quiet"))),
    h("p", { class: "stats-line" }, [
      student.email,
      tn("{n} request", "{n} requests", student.requests),
      t("registered {date}", { date: formatDateTime(student.createdAt) }),
      student.lastLoginAt ? t("last sign-in {date}", { date: formatDateTime(student.lastLoginAt) }) : t("never signed in"),
    ].join(" · ")));
}

function render() {
  const words = searchInput.value.trim().toLowerCase();
  const shown = page.students.filter((student) =>
    !words || student.name.toLowerCase().includes(words) || student.email.includes(words));
  listBox.replaceChildren(...(shown.length ? shown.map(studentCard)
    : [h("p", { class: "empty" }, page.students.length ? t("No students match this search.") : t("No student accounts yet."))]));
}

async function load() {
  const data = await api("/api/students");
  errorBox.hidden = true;
  page.students = data.students;
  const working = data.students.filter((student) => student.canSignIn).length;
  $("#listNote").textContent = tn("{n} account, {working} can sign in", "{n} accounts, {working} can sign in",
    data.students.length, { working }) + (data.demoMode ? t(". Demo students work only while DEMO_MODE is on.") : "");
  render();
}

async function setActive(student, active) {
  const question = active ? t("Switch on the account of {name}?", { name: student.name })
    : t("Switch off the account of {name}? The student can not sign in any more; the requests stay.", { name: student.name });
  if (!window.confirm(question)) return;
  try {
    await api(`/api/students/${student.id}`, { method: "PATCH", body: { active } });
    await load();
  } catch (error) {
    showError(error.message);
  }
}

async function resetPassword(student) {
  if (!window.confirm(t("Make a new temporary password for {name}? The current one stops working.", { name: student.name }))) return;
  try {
    const result = await api(`/api/students/${student.id}/reset-password`, { method: "POST" });
    await load();
    showPassword(result.student, result.temporaryPassword);
  } catch (error) {
    showError(error.message);
  }
}

searchInput.addEventListener("input", render);

async function start() {
  const me = await initStaffPage("students");
  if (!me) return;
  if (!me.isAdmin) {
    window.location.href = "/dashboard.html";       // the server refuses this page to others anyway
    return;
  }
  await load();
}

start().catch((error) => showError(error.message));
