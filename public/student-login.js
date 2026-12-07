// Student sign in and new student accounts.
"use strict";

const params = new URLSearchParams(window.location.search);
// where to go afterwards: only a page of this site, never another website
const nextPage = (() => {
  const value = params.get("next") || "";
  return value.startsWith("/") && !value.startsWith("//") ? value : "/";
})();

const signInForm = $("#signInForm");
const registerForm = $("#registerForm");
const googleForm = $("#googleForm");
const LOGIN_FIELDS = { email: $("#loginEmail"), password: $("#loginPassword") };
const REGISTER_FIELDS = { name: $("#regName"), email: $("#regEmail"), password: $("#regPassword") };
let passwordMin = 8;
let emailDomains = [];          // the university's domains (ALLOWED_EMAIL_DOMAINS); none = any address
let waitingEmail = "";          // an address that waits for its confirmation link
let googleEnabled = false;

// mode: "signin", "register", or "google" (a new student back from Google, see googleForm)
function showMode(mode) {
  const register = mode === "register";
  const google = mode === "google";
  $("#checkEmailBox").hidden = true;
  signInForm.hidden = register || google;
  registerForm.hidden = !register;
  googleForm.hidden = !google;
  $(".tabs-row").hidden = google;
  $("#signInTab").setAttribute("aria-pressed", String(!register));
  $("#registerTab").setAttribute("aria-pressed", String(register));
  $("#loginTitle").textContent = register || google ? t("Create a student account") : t("Student sign in");
  $("#loginSubtitle").textContent = register || google
    ? t("One account for all your requests to the help desk.")
    : t("Sign in to send requests and follow the answers of the desk.");
}

// Mark every empty field; returns false when something is missing.
// `messages` says for every field what to write when it is empty.
function requireFields(fields, messages) {
  let first = null;
  for (const [key, input] of Object.entries(fields)) {
    if (!input.value.trim()) {
      markField(input, messages[key]);
      first = first || input;
    }
  }
  if (first) first.focus();
  return !first;
}

function showServerError(error, fields, message) {
  const input = fields[error.field];
  if (input) {
    markField(input, error.message);
    input.focus();
  } else {
    message.textContent = error.message;
  }
}

/* "Check your email": the account works after the link from the letter (app/confirmations.py).
   `text` says why; in a demo without email the link is shown right here. */
function showCheckEmail(email, text, demoLink) {
  waitingEmail = email;
  for (const part of [signInForm, registerForm, googleForm, $(".tabs-row"), $("#googleBox"), $("#demoBox")]) part.hidden = true;
  $("#loginTitle").textContent = t("Check your email");
  $("#loginSubtitle").textContent = t("One step left: confirm that the address is yours.");
  $("#checkEmailText").textContent = text;
  $("#resendMessage").textContent = "";
  showDemoLink(demoLink);
  $("#checkEmailBox").hidden = false;
}

function showDemoLink(link) {
  $("#confirmDemoBox").hidden = !link;
  if (link) $("#confirmDemoLink").href = link;
}

$("#resendButton").addEventListener("click", async () => {
  const button = $("#resendButton");
  button.disabled = true;
  try {
    const result = await api("/api/student/confirm/resend", { method: "POST", body: { email: waitingEmail } });
    // the same words whether the address waits for a link or not (app/confirmations.py)
    $("#resendMessage").textContent = tn(
      "If this address waits for its link, we have sent a new one. It works for {n} hour.",
      "If this address waits for its link, we have sent a new one. It works for {n} hours.", result.hours);
    showDemoLink(result.demoLink);
  } catch (error) {
    $("#resendMessage").textContent = error.message;
  }
  button.disabled = false;
});

$("#backToSignIn").addEventListener("click", () => {
  showMode("signin");
  $("#googleBox").hidden = !googleEnabled;
  $("#demoBox").hidden = !$("#demoList").children.length;
});

signInForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearFields(signInForm);
  const message = $("#signInMessage");
  message.textContent = "";
  message.classList.remove("ok");
  if (!requireFields(LOGIN_FIELDS, { email: t("Please enter your email."), password: t("Please enter your password.") })) return;
  const button = signInForm.querySelector("button[type=submit]");
  button.disabled = true;
  try {
    const student = await api("/api/student/login", { method: "POST",
      body: { email: LOGIN_FIELDS.email.value.trim(), password: LOGIN_FIELDS.password.value } });
    // a temporary password from the admin has to be replaced before anything else
    window.location.href = student.mustChangePassword ? "/student-account.html" : nextPage;
  } catch (error) {
    button.disabled = false;
    if (error.code === "email_not_confirmed") {
      showCheckEmail(LOGIN_FIELDS.email.value.trim(), error.message, null);
      return;
    }
    showServerError(error, LOGIN_FIELDS, message);
  }
});

registerForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearFields(registerForm);
  const message = $("#registerMessage");
  message.textContent = "";
  if (!requireFields(REGISTER_FIELDS, { name: t("Please enter your name."),
    email: t("Please enter your university email."), password: t("Please enter your password.") })) return;
  const problems = [];
  if (!universityEmail(REGISTER_FIELDS.email.value)) {
    problems.push([REGISTER_FIELDS.email, t("Use your university email: {domains}.",
      { domains: emailDomains.map((domain) => `@${domain}`).join(", ") })]);
  }
  if (REGISTER_FIELDS.password.value.length < passwordMin) {
    problems.push([REGISTER_FIELDS.password, t("The password must have at least {n} characters.", { n: passwordMin })]);
  }
  if (problems.length) {         // every problem at once, the first one gets the focus
    problems.forEach(([input, text]) => markField(input, text));
    problems[0][0].focus();
    return;
  }
  if (!$("#regConsent").checked) {
    message.textContent = t("Please agree to the processing of your personal data.");
    return;
  }
  const button = registerForm.querySelector("button[type=submit]");
  button.disabled = true;
  try {
    const result = await api("/api/student/register", { method: "POST", body: {
      name: REGISTER_FIELDS.name.value.trim(), email: REGISTER_FIELDS.email.value.trim(),
      password: REGISTER_FIELDS.password.value, consent: true } });
    if (!result.checkEmail) {                 // a site without the email check: signed in already
      window.location.href = nextPage;
      return;
    }
    button.disabled = false;
    showCheckEmail(result.email, tn(
      "We have sent a link to {email}. Open it within {n} hour to start using your account. If the letter does not come, look in the spam folder.",
      "We have sent a link to {email}. Open it within {n} hours to start using your account. If the letter does not come, look in the spam folder.",
      result.hours, { email: result.email }), result.demoLink);
  } catch (error) {
    showServerError(error, REGISTER_FIELDS, message);
    button.disabled = false;
  }
});

googleForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearFields(googleForm);
  const message = $("#googleMessage");
  message.textContent = "";
  const nameInput = $("#googleName");
  if (!nameInput.value.trim()) {
    markField(nameInput, t("Please enter your name."));
    nameInput.focus();
    return;
  }
  if (!$("#googleConsent").checked) {
    message.textContent = t("Please agree to the processing of your personal data.");
    return;
  }
  const button = googleForm.querySelector("button[type=submit]");
  button.disabled = true;
  try {
    const result = await api("/api/auth/google/register", { method: "POST",
      body: { name: nameInput.value.trim(), consent: true } });
    window.location.href = result.next || nextPage;
  } catch (error) {
    message.textContent = error.message;
    button.disabled = false;
  }
});

// A new student back from Google: show the email and the name Google gave.
async function finishGoogleSignIn() {
  try {
    const pending = await api("/api/auth/google/pending");
    $("#googleIntro").textContent = t("You signed in with Google as {email}. Check your name and agree to the processing of your personal data to create your account.", { email: pending.email });
    $("#googleName").value = pending.name;
    showMode("google");
  } catch (error) {
    showMode("signin");
    $("#signInMessage").textContent = error.message;
  }
}

// The same rule as the server (in_allowed_domain in app/schemas.py): the domain or a subdomain of it.
function universityEmail(address) {
  const domain = address.trim().toLowerCase().split("@").pop();
  return !emailDomains.length || emailDomains.some((allowed) => domain === allowed || domain.endsWith(`.${allowed}`));
}

// A request text kept in this tab (public/app.js keeps it while the student types)
function keptDraft() {
  try {
    return Boolean(window.sessionStorage.getItem(DRAFT_KEY));
  } catch {
    return false;
  }
}

$("#signInTab").addEventListener("click", () => showMode("signin"));
$("#registerTab").addEventListener("click", () => showMode("register"));

async function start() {
  showMode(params.get("mode"));
  const [me, config] = await Promise.all([initStudentNav("login"), api("/api/config")]);
  if (me.loggedIn) {                 // already signed in
    window.location.href = nextPage;
    return;
  }
  const domains = config.emailDomains.map((domain) => `@${domain}`).join(", ");
  googleEnabled = config.googleSignIn;
  if (config.googleSignIn) {
    $("#googleButton").href = `/api/auth/google/start?for=student&next=${encodeURIComponent(nextPage)}`;
    $("#googleBox").hidden = params.get("mode") === "google";
  }
  if (params.get("google")) $("#signInMessage").textContent = googleProblem(params.get("google"), domains, "student");
  if (params.get("mode") === "google") await finishGoogleSignIn();
  passwordMin = config.limits.passwordMin;
  emailDomains = config.emailDomains;
  if (keptDraft()) {           // the sign-in ran out while the student was writing (defect D-01)
    signInForm.prepend(h("p", { class: "banner info" }, t("Your text is kept in this tab: it comes back after you sign in.")));
  }
  $("#passwordHint").textContent = t("At least {n} characters. A long phrase is better than a short tricky word.", { n: passwordMin });
  if (config.emailDomains.length) {          // only university addresses can register
    LOGIN_FIELDS.email.placeholder = REGISTER_FIELDS.email.placeholder = `name@${config.emailDomains[0]}`;
    $("#emailHint").textContent = t("Use your university email: {domains}.", { domains });
    $("#emailHint").hidden = false;
  }
  if (params.get("reset") === "done") {      // back from the page of a new password
    $("#signInMessage").textContent = t("Your password has been changed. Sign in with the new one.");
    $("#signInMessage").classList.add("ok");
  }
  if (config.demoMode && config.demoStudents && config.demoStudents.length) {
    $("#demoList").replaceChildren(...config.demoStudents.map((student) =>
      h("li", {}, h("button", { type: "button", "aria-label": t("Use the demo account of {name}", { name: student.name }), onclick: () => {
        showMode("signin");
        LOGIN_FIELDS.email.value = student.email;
        LOGIN_FIELDS.password.value = student.password;
        LOGIN_FIELDS.password.focus();
      } }, h("span", {}, student.name), h("code", {}, student.password)))));
    $("#demoBox").hidden = !googleForm.hidden;       // not while a new student finishes the Google sign-in
  }
}

start().catch((error) => { $("#signInMessage").textContent = error.message; });
