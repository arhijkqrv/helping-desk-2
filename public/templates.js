// Ready answers: a department keeps its own templates, the admin keeps the common ones.
"use strict";

const templateForm = $("#templateForm");
const formMessage = $("#formMessage");
const listBox = $("#templateList");
const errorBox = $("#pageError");
let me = null;
let editing = null;          // the id of the template in the form, null for a new one

function showError(message) {
  errorBox.textContent = message;
  errorBox.hidden = false;
}

// A department changes its own templates, the admin every template.
function canChange(template) {
  return me.isAdmin || template.department === me.department;
}

// The form turns into "Edit template" with the text filled in, so a typo is fixed in place.
function startEditing(template) {
  editing = template ? template.id : null;
  $("#formTitle").textContent = template ? t("Edit template") : t("New template");
  $("#saveButton").textContent = template ? t("Save changes") : t("Save template");
  $("#cancelButton").hidden = !template;
  formMessage.textContent = "";
  if (!template) {
    templateForm.reset();
    return;
  }
  $("#templateTitle").value = template.title;
  $("#templateLanguage").value = template.language;
  $("#templateBody").value = template.body;
  $("#templateTitle").focus();
}

async function loadTemplates() {
  const templates = await api("/api/templates");
  errorBox.hidden = true;
  $("#listNote").textContent = me.isAdmin
    ? t("As admin you see the templates of every department. New ones are for all departments.")
    : t("Common templates and the templates of your department.");
  if (!templates.length) {
    listBox.replaceChildren(h("p", { class: "meta" }, t("No templates yet.")));
    return;
  }
  listBox.replaceChildren(...templates.map((template) =>
    h("article", { class: "template-item" },
      h("div", { class: "template-head" },
        h("div", { class: "ai-row" },
          h("strong", {}, template.title),
          chip(languageName(me.languages[template.language] || template.language), "chip-outline"),
          chip(template.common ? t("all departments") : departmentName(me.departmentLabels[template.department] || template.department),
            template.common ? "chip-purple" : "chip-outline")),
        canChange(template)
          ? h("div", { class: "actions" },
              h("button", { class: "btn btn-quiet btn-small", type: "button",
                "aria-label": t("Edit the template {title}", { title: template.title }),
                onclick: () => startEditing(template) }, t("Edit")),
              h("button", { class: "btn btn-danger btn-small", type: "button",
                "aria-label": t("Delete the template {title}", { title: template.title }),
                onclick: () => removeTemplate(template) }, t("Delete")))
          : null),
      h("pre", {}, template.body))));
}

async function removeTemplate(template) {
  if (!window.confirm(t("Delete the template \"{title}\"?", { title: template.title }))) return;
  try {
    await api(`/api/templates/${template.id}`, { method: "DELETE" });
    if (editing === template.id) startEditing(null);
    await loadTemplates();
  } catch (error) {
    showError(t("Could not delete the template: {error}", { error: error.message }));
  }
}

templateForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  formMessage.textContent = "";
  const body = {
    title: $("#templateTitle").value.trim(),
    language: $("#templateLanguage").value,
    body: $("#templateBody").value.trim(),
  };
  if (!body.title || !body.body) {
    formMessage.textContent = t("Please fill in the title and the text.");
    return;
  }
  try {
    if (editing) await api(`/api/templates/${editing}`, { method: "PUT", body });
    else await api("/api/templates", { method: "POST", body });
    startEditing(null);
    await loadTemplates();
  } catch (error) {
    formMessage.textContent = error.message;
  }
});

$("#cancelButton").addEventListener("click", () => startEditing(null));

async function start() {
  me = await initStaffPage("templates");
  if (!me) return;
  Object.entries(me.languages).forEach(([code, label]) =>
    $("#templateLanguage").append(h("option", { value: code }, languageName(label))));
  await loadTemplates();
}

start().catch((error) => showError(error.message));
