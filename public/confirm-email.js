// The link from the confirmation letter of a new account (app/confirmations.py):
// the address is confirmed, the account starts working and is signed in.
"use strict";

// The secret is in the part of the address after "#". It is read once and taken out of the
// address bar, so it does not stay in the history of the browser.
const token = new URLSearchParams(window.location.hash.slice(1)).get("token") || "";
if (token) window.history.replaceState(null, "", window.location.pathname);

function failed(message) {
  $("#confirmTitle").textContent = t("The link did not work");
  $("#confirmText").textContent = message;
  $("#confirmSignIn").hidden = false;
}

async function start() {
  if (!token) {
    failed(t("This link does not work any more. Sign in to ask for a new one."));
  } else {
    try {
      const student = await api("/api/student/confirm", { method: "POST", body: { token } });
      $("#confirmTitle").textContent = t("Your email is confirmed");
      $("#confirmText").textContent = t("Welcome, {name}! Your account works now.", { name: student.name });
      $("#confirmNext").hidden = false;
      $("#confirmNext").focus();
    } catch (error) {
      failed(error.message);
    }
  }
  initStudentNav(null);          // after the link: the menu shows the account that is signed in now
}

start();
