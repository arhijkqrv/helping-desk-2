// A student's own account: name, email and a form to change the password.
"use strict";

const passwordForm = $("#passwordForm");
const formMessage = $("#formMessage");

function say(text, ok) {
  formMessage.textContent = text;
  formMessage.className = ok ? "form-message ok" : "form-message";
}

async function start() {
  const [me, config] = await Promise.all([initStudentNav("account"), api("/api/config")]);
  if (!me.loggedIn) {
    window.location.href = studentLoginLink();
    return;
  }
  const passwordMin = config.limits.passwordMin;
  $("#profileName").textContent = me.name;
  $("#profileEmail").textContent = me.email;
  $("#temporaryNote").hidden = !me.mustChangePassword;
  $("#passwordHint").textContent = t("At least {n} characters. A long phrase is better than a short tricky word.", { n: passwordMin });

  passwordForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    say("");
    const current = $("#currentPassword").value;
    const next = $("#newPassword").value;
    if (!current || !next) return say(t("Fill in the current and the new password."));
    if (next.length < passwordMin) return say(t("The password must have at least {n} characters.", { n: passwordMin }));
    if (next !== $("#repeatPassword").value) return say(t("The two new passwords are not the same."));

    const button = passwordForm.querySelector("button[type=submit]");
    button.disabled = true;
    try {
      await api("/api/student/password", { method: "POST", body: { current, new: next } });
      if (me.mustChangePassword) {
        window.location.href = "/my-requests.html";      // the temporary password is gone: go on
        return;
      }
      passwordForm.reset();
      say(t("Password changed. Other browsers were signed out."), true);
    } catch (error) {
      say(error.message);
    }
    button.disabled = false;
  });
}

start().catch((error) => {
  $("#pageError").textContent = error.message;
  $("#pageError").hidden = false;
});
