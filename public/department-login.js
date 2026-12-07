// Desk login page: everybody signs in with a personal account.
"use strict";

const loginForm = $("#loginForm");
const emailInput = $("#email");
const passwordInput = $("#password");
const loginMessage = $("#loginMessage");

// Somebody with a temporary password has to choose their own before anything else.
function firstPage(person) {
  return person.mustChangePassword ? "/account.html" : "/dashboard.html";
}

async function prepare() {
  if (new URLSearchParams(window.location.search).get("reset") === "done") {     // back from a new password
    loginMessage.textContent = t("Your password has been changed. Sign in with the new one.");
    loginMessage.classList.add("ok");
  }
  const me = await api("/api/auth/me");
  if (me.loggedIn) {                       // already signed in
    window.location.href = firstPage(me);
    return;
  }
  const config = await api("/api/config");
  if (config.googleSignIn) $("#googleBox").hidden = false;
  const problem = new URLSearchParams(window.location.search).get("google");
  if (problem) {
    loginMessage.textContent = googleProblem(problem, config.emailDomains.map((domain) => `@${domain}`).join(", "), "staff");
  }
  if (config.demoMode && config.demoAccounts && config.demoAccounts.length) {
    $("#demoList").replaceChildren(...config.demoAccounts.map((account) =>
      h("li", {}, h("button", { type: "button", "aria-label": t("Use the demo account of {name}", { name: account.name }), onclick: () => {
        emailInput.value = account.email;
        passwordInput.value = account.password;
        passwordInput.focus();
      } }, h("span", {}, h("strong", {}, account.department === "Admin" ? t("Admin") : departmentName(account.department)),
        ` · ${account.name}`), h("code", {}, account.password)))));
    $("#demoBox").hidden = false;
  }
}

loginForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  loginMessage.textContent = "";
  loginMessage.classList.remove("ok");
  if (!emailInput.value.trim() || !passwordInput.value) {
    loginMessage.textContent = t("Enter your email and password.");
    return;
  }
  const button = loginForm.querySelector("button[type=submit]");
  button.disabled = true;
  try {
    const person = await api("/api/auth/login", {
      method: "POST",
      body: { email: emailInput.value.trim(), password: passwordInput.value },
    });
    window.location.href = firstPage(person);
  } catch (error) {
    loginMessage.textContent = error.message;
    button.disabled = false;
  }
});

prepare().catch((error) => { loginMessage.textContent = error.message; });
