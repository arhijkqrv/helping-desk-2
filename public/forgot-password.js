// "Forgot your password?": a one-time link to the email of the account (app/passwords.py).
// ?for=staff is the page for the desk; without it the page is for students.
"use strict";

const account = new URLSearchParams(window.location.search).get("for") === "staff" ? "staff" : "student";
const forgotForm = $("#forgotForm");
const emailInput = $("#forgotEmail");
const forgotMessage = $("#forgotMessage");

forgotForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearFields(forgotForm);
  forgotMessage.textContent = "";
  const email = emailInput.value.trim();
  if (!email) {
    markField(emailInput, t("Please enter your email."));
    emailInput.focus();
    return;
  }
  const button = forgotForm.querySelector("button[type=submit]");
  button.disabled = true;
  try {
    const result = await api("/api/password/forgot", { method: "POST", body: { email, account } });
    // the same words whether the email has an account or not (see app/passwords.py)
    $("#sentBox").textContent = tn(
      "If an account with this email exists, we have sent a link to it. The link works for {n} minute; if the letter does not come, look in the spam folder.",
      "If an account with this email exists, we have sent a link to it. The link works for {n} minutes; if the letter does not come, look in the spam folder.",
      result.minutes);
    $("#sentBox").hidden = false;
    $("#demoLinkBox").hidden = !result.demoLink;
    if (result.demoLink) $("#demoLink").href = result.demoLink;
  } catch (error) {
    if (error.field === "email") markField(emailInput, error.message);
    else forgotMessage.textContent = error.message;
  }
  button.disabled = false;
});

async function start() {
  $("#backLink").href = account === "staff" ? "/department-login.html" : "/student-login.html";
  const [config] = await Promise.all([api("/api/config"), initStudentNav(null)]);
  if (account === "student" && config.emailDomains.length) emailInput.placeholder = `name@${config.emailDomains[0]}`;
  emailInput.focus();
}

start().catch((error) => { forgotMessage.textContent = error.message; });
