// A new password with the one-time link from the email (app/passwords.py).
"use strict";

// The secret is in the part of the address after "#". It is read once and taken out of the
// address bar, so it does not stay in the history of the browser.
const token = new URLSearchParams(window.location.hash.slice(1)).get("token") || "";
if (token) window.history.replaceState(null, "", window.location.pathname);

const resetForm = $("#resetForm");
const resetMessage = $("#resetMessage");
const PAGES = {
  student: { signIn: "/student-login.html", newLink: "/forgot-password.html" },
  staff: { signIn: "/department-login.html", newLink: "/forgot-password.html?for=staff" },
};
let passwordMin = 8;
let pages = PAGES.student;

function deadLink(text) {
  $("#resetSubtitle").textContent = text;
  resetForm.hidden = true;
  $("#newLinkLink").hidden = false;
}

resetForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  resetMessage.textContent = "";
  const password = $("#newPassword").value;
  if (password.length < passwordMin) {
    resetMessage.textContent = t("The password must have at least {n} characters.", { n: passwordMin });
    return;
  }
  if (password !== $("#repeatPassword").value) {
    resetMessage.textContent = t("The two new passwords are not the same.");
    return;
  }
  const button = resetForm.querySelector("button[type=submit]");
  button.disabled = true;
  try {
    await api("/api/password/reset", { method: "POST", body: { token, password } });
    window.location.href = `${pages.signIn}?reset=done`;     // the sign-in page says that it worked
  } catch (error) {
    if (error.field) resetMessage.textContent = error.message;
    else deadLink(error.message);
    button.disabled = false;
  }
});

async function start() {
  const [config] = await Promise.all([api("/api/config"), initStudentNav(null)]);
  passwordMin = config.limits.passwordMin;
  $("#passwordHint").textContent = t("At least {n} characters. A long phrase is better than a short tricky word.", { n: passwordMin });
  if (!token) {
    deadLink(t("Open this page with the link from the letter, or ask for a new link."));
    return;
  }
  try {
    const link = await api("/api/password/check", { method: "POST", body: { token } });
    pages = PAGES[link.account] || PAGES.student;
    $("#signInLink").href = pages.signIn;
    $("#newLinkLink").href = pages.newLink;
    $("#resetSubtitle").textContent = t("Choose a new password for {email}.", { email: link.email });
    resetForm.hidden = false;
    $("#newPassword").focus();
  } catch (error) {
    deadLink(error.message);
  }
}

start().catch((error) => deadLink(error.message));
