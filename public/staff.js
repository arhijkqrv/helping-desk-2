// Staff accounts (admins only): create, move, switch off, reset a password.
"use strict";

const accountForm = $("#accountForm");
const formMessage = $("#formMessage");
const listBox = $("#accountList");
const errorBox = $("#pageError");
const passwordBox = $("#passwordBox");
const ADMIN_UNIT = "admin";           // value of "Works in" that means: an admin, no department

const page = { me: null, accounts: [], labels: {}, editing: null };

function showError(message) {
  errorBox.textContent = message;
  errorBox.hidden = false;
}

// A temporary password is shown once, right after it was made. The server keeps only its hash.
function showPassword(account, password) {
  passwordBox.replaceChildren(
    h("div", {}, t("Temporary password for {name} ({email}):", { name: account.name, email: account.email })),
    h("code", {}, password),
    h("div", {}, t("Pass it to the person now. It is shown only once; they choose their own at the first sign-in.")));
  passwordBox.hidden = false;
  passwordBox.scrollIntoView({ block: "nearest" });
}

function unitOf(account) {
  return account.isAdmin ? t("Admin") : departmentName(account.departmentLabel);
}

function startEditing(account) {
  page.editing = account ? account.id : null;
  $("#formTitle").textContent = account ? t("Edit {name}", { name: account.name }) : t("New account");
  $("#saveButton").textContent = account ? t("Save changes") : t("Create account");
  $("#cancelButton").hidden = !account;
  $("#accountEmail").disabled = Boolean(account);       // the login of an account never changes
  formMessage.textContent = "";
  if (!account) {
    accountForm.reset();
    return;
  }
  $("#accountName").value = account.name;
  $("#accountEmail").value = account.email;
  $("#accountUnit").value = account.isAdmin ? ADMIN_UNIT : account.department;
  $("#accountName").focus();
}

function accountCard(account) {
  const mine = account.id === page.me.id;
  // "Switch off" is red, so that it never looks like "Edit"
  const button = (label, action, hint, kind = "btn-quiet") => h("button", { class: `btn ${kind} btn-small`, type: "button",
    "aria-label": `${label}: ${account.name}`, disabled: Boolean(hint), title: hint || null, onclick: action }, label);
  const own = mine ? t("This is your own account") : "";
  return h("article", { class: "template-item" },
    h("div", { class: "template-head" },
      h("div", { class: "ai-row" },
        h("strong", {}, account.name),
        chip(unitOf(account), account.isAdmin ? "chip-purple" : "chip-outline"),
        mine ? chip(t("you"), "chip-outline") : null,
        account.active ? null : chip(t("switched off"), "chip-alert"),
        account.active && !account.canSignIn ? chip(t("demo: can not sign in"), "chip-high") : null,
        account.mustChangePassword ? chip(t("temporary password"), "chip-high") : null,
        account.isDemo ? chip(t("demo"), "chip-outline") : null),
      h("div", { class: "actions" },
        button(t("Edit"), () => startEditing(account)),
        button(t("Reset password"), () => resetPassword(account), own),
        button(account.active ? t("Switch off") : t("Switch on"), () => setActive(account, !account.active), own,
          account.active ? "btn-danger" : "btn-quiet"))),
    h("p", { class: "stats-line" }, `${account.email} · `, account.lastLoginAt
      ? t("last sign-in {date}", { date: formatDateTime(account.lastLoginAt) }) : t("never signed in")));
}

async function load() {
  const data = await api("/api/staff");
  errorBox.hidden = true;
  page.accounts = data.accounts;
  page.labels = data.departmentLabels;
  const working = data.accounts.filter((account) => account.canSignIn).length;
  $("#listNote").textContent = tn("{n} account, {working} can sign in", "{n} accounts, {working} can sign in",
    data.accounts.length, { working }) + (data.demoMode ? t(". Demo accounts work only while DEMO_MODE is on.") : "");
  listBox.replaceChildren(...data.accounts.map(accountCard));
  return data;
}

async function setActive(account, active) {
  const question = active ? t("Switch on the account of {name}?", { name: account.name })
    : t("Switch off the account of {name}? Their open requests become free for colleagues.", { name: account.name });
  if (!window.confirm(question)) return;
  try {
    await api(`/api/staff/${account.id}`, { method: "PATCH", body: { active } });
    await load();
  } catch (error) {
    showError(error.message);
  }
}

async function resetPassword(account) {
  if (!window.confirm(t("Make a new temporary password for {name}? The current one stops working.", { name: account.name }))) return;
  try {
    const result = await api(`/api/staff/${account.id}/reset-password`, { method: "POST" });
    await load();
    showPassword(result.account, result.temporaryPassword);
  } catch (error) {
    showError(error.message);
  }
}

accountForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  formMessage.textContent = "";
  const unit = $("#accountUnit").value;
  const body = {
    name: $("#accountName").value.trim(),
    isAdmin: unit === ADMIN_UNIT,
    department: unit === ADMIN_UNIT ? null : unit,
  };
  if (!body.name || !unit || (!page.editing && !$("#accountEmail").value.trim())) {
    formMessage.textContent = t("Fill in the name, the email and where the person works.");
    return;
  }
  try {
    if (page.editing) {
      await api(`/api/staff/${page.editing}`, { method: "PATCH", body });
      passwordBox.hidden = true;
    } else {
      const result = await api("/api/staff", { method: "POST",
        body: { ...body, email: $("#accountEmail").value.trim() } });
      showPassword(result.account, result.temporaryPassword);
    }
    startEditing(null);
    await load();
  } catch (error) {
    formMessage.textContent = error.message;
  }
});

$("#cancelButton").addEventListener("click", () => startEditing(null));

async function start() {
  page.me = await initStaffPage("staff");
  if (!page.me) return;
  if (!page.me.isAdmin) {
    window.location.href = "/dashboard.html";       // the server refuses these pages to others anyway
    return;
  }
  const data = await load();
  const unit = $("#accountUnit");
  unit.append(h("option", { value: "", selected: true, disabled: true }, t("Choose a department...")));
  data.departments.forEach((name) => unit.append(h("option", { value: name }, departmentName(data.departmentLabels[name] || name))));
  unit.append(h("option", { value: ADMIN_UNIT }, t("Admin (all departments, manages accounts)")));
}

start().catch((error) => showError(error.message));
