// My account: who I am and a form to change my own password.
"use strict";

const passwordForm = $("#passwordForm");
const formMessage = $("#formMessage");

function say(text, ok) {
  formMessage.textContent = text;
  formMessage.className = ok ? "form-message ok" : "form-message";
}

async function start() {
  const me = await initStaffPage("account");
  if (!me) return;
  $("#profileName").textContent = me.name;
  $("#profileEmail").textContent = me.email;
  $("#profileDepartment").textContent = me.isAdmin ? t("All departments")
    : departmentName(me.departmentLabels[me.department] || me.department);
  $("#profileRole").textContent = me.isAdmin ? t("Admin") : t("Staff member");
  $("#temporaryNote").hidden = !me.mustChangePassword;
  $("#passwordHint").textContent = t("At least {n} characters. A long phrase is better than a short tricky word.", { n: me.passwordMin });

  passwordForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    say("");
    const current = $("#currentPassword").value;
    const next = $("#newPassword").value;
    if (!current || !next) return say(t("Fill in the current and the new password."));
    if (next.length < me.passwordMin) return say(t("The password must have at least {n} characters.", { n: me.passwordMin }));
    if (next !== $("#repeatPassword").value) return say(t("The two new passwords are not the same."));

    const button = passwordForm.querySelector("button[type=submit]");
    button.disabled = true;
    try {
      await api("/api/auth/password", { method: "POST", body: { current, new: next } });
      if (me.mustChangePassword) {
        window.location.href = "/dashboard.html";      // the temporary password is gone: start working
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
