// FAQ editor for staff: a department keeps the answers of its own category, the admin keeps all.
"use strict";

const faqForm = $("#faqForm");
const formMessage = $("#formMessage");
const listBox = $("#faqList");
const errorBox = $("#pageError");
// an answer handed over from a conversation on the dashboard (not DRAFT_KEY: that name is
// taken by public/common.js, and a second one would stop this whole script, defect D-09)
const FAQ_DRAFT_KEY = "faqDraft";

const listMessage = $("#listMessage");

// translation: the server has the translation model (app/translate.py), so the editor offers it
const editor = { me: null, articles: [], categories: [], languages: {}, editing: null, language: "", translation: false };

function showError(message) {
  errorBox.textContent = message;
  errorBox.hidden = false;
}

function fillForm(article) {
  $("#faqCategory").value = article.category;
  $("#faqLanguage").value = article.language;
  $("#faqQuestion").value = article.question;
  $("#faqAnswer").value = article.answer;
  $("#faqPublished").checked = article.published !== false;
}

function startEditing(article) {
  editor.editing = article ? article.id : null;
  $("#formTitle").textContent = article ? t("Edit answer") : t("New answer");
  $("#saveButton").textContent = article ? t("Save changes") : t("Save answer");
  $("#cancelButton").hidden = !article;
  $("#draftNote").hidden = true;
  $("#translateRow").hidden = !editor.translation || Boolean(article);
  formMessage.textContent = "";
  if (article) {
    fillForm(article);
    $("#faqQuestion").focus();
  } else {
    faqForm.reset();
  }
}

function drawList() {
  const shown = editor.articles.filter((article) => !editor.language || article.language === editor.language);
  $("#listNote").textContent = editor.me.isAdmin
    ? tn("{n} answer of all departments", "{n} answers of all departments", shown.length)
    : tn("{n} answer of your department", "{n} answers of your department", shown.length);
  if (!shown.length) {
    listBox.replaceChildren(h("p", { class: "meta" }, t("No answers yet. Add the first one on the left.")));
    return;
  }
  listBox.replaceChildren(...shown.map((article) =>
    h("article", { class: "template-item" },
      h("div", { class: "template-head" },
        h("strong", {}, article.question),
        h("div", { class: "actions" },
          // the example answers already exist in every language; a translation is not translated again
          editor.translation && !article.isDemo && !article.translatedFrom
            ? h("button", { class: "btn btn-quiet btn-small", type: "button",
              "aria-label": t("Translate the answer {question} into the other languages", { question: article.question }),
              onclick: (event) => translateArticle(article, event.currentTarget) }, t("Translate"))
            : null,
          h("button", { class: "btn btn-quiet btn-small", type: "button",
            "aria-label": t("Edit the answer {question}", { question: article.question }),
            onclick: () => startEditing(article) }, t("Edit")),
          h("button", { class: "btn btn-danger btn-small", type: "button",
            "aria-label": t("Delete the answer {question}", { question: article.question }),
            onclick: () => removeArticle(article) }, t("Delete")))),
      h("div", { class: "ai-row section-gap" },
        chip(categoryName(article.category), "chip-purple"),
        chip(languageName(editor.languages[article.language] || article.language), "chip-outline"),
        article.published ? null : chip(t("hidden from students"), "chip-high"),
        article.translatedFrom ? chip(t("machine translation"), "chip-outline") : null,
        article.isDemo ? chip(t("example"), "chip-outline") : null),
      h("pre", {}, article.answer),
      h("p", { class: "stats-line" },
        t("Opened {views} times · helped {yes} · did not help {no} · added by {author}", {
          views: article.views, yes: article.helpfulYes, no: article.helpfulNo, author: article.createdBy })))));
}

async function load() {
  const data = await api("/api/faq/manage");
  errorBox.hidden = true;
  editor.articles = data.articles;
  editor.categories = data.categories;
  editor.languages = data.languages;
  editor.translation = Boolean(data.translation);
  $("#translateRow").hidden = !editor.translation || Boolean(editor.editing);
  drawList();
}

// Machine translation into the languages the answer does not have yet. It takes a few seconds;
// the translations get the "Published" mark of the answer: shown to students if it is, hidden if not.
async function translateArticle(article, button) {
  listMessage.textContent = t("Translating into the other languages… about 10 seconds.");
  if (button) button.disabled = true;
  try {
    const result = await api(`/api/faq/${article.id}/translate`, { method: "POST" });
    await load();
    const languages = result.created.map((item) => languageName(editor.languages[item.language] || item.language)).join(", ");
    if (!result.created.length) listMessage.textContent = t("This answer already has translations in every language.");
    else if (result.created[0].published) listMessage.textContent = t("Translations added and published: {languages}.", { languages });
    else listMessage.textContent = t("Translations added, hidden like this answer: {languages}.", { languages });
  } catch (error) {
    listMessage.textContent = "";
    showError(t("Could not translate the answer: {error}", { error: error.message }));
  } finally {
    if (button) button.disabled = false;
  }
}

async function removeArticle(article) {
  if (!window.confirm(t("Delete the answer \"{question}\"?", { question: article.question }))) return;
  try {
    await api(`/api/faq/${article.id}`, { method: "DELETE" });
    if (editor.editing === article.id) startEditing(null);
    await load();
  } catch (error) {
    showError(t("Could not delete the answer: {error}", { error: error.message }));
  }
}

faqForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  formMessage.textContent = "";
  const body = {
    category: $("#faqCategory").value,
    language: $("#faqLanguage").value,
    question: $("#faqQuestion").value.trim(),
    answer: $("#faqAnswer").value.trim(),
    published: $("#faqPublished").checked,
  };
  if (!body.question || !body.answer) {
    formMessage.textContent = t("Please write the question and the answer.");
    return;
  }
  const alsoTranslate = !editor.editing && editor.translation && $("#faqTranslate").checked;
  try {
    let saved;
    if (editor.editing) saved = await api(`/api/faq/${editor.editing}`, { method: "PUT", body });
    else saved = await api("/api/faq", { method: "POST", body });
    startEditing(null);
    await load();
    if (alsoTranslate) await translateArticle(saved, null);
  } catch (error) {
    formMessage.textContent = error.message;
  }
});

$("#cancelButton").addEventListener("click", () => startEditing(null));

// An answer written in a conversation can be handed over from the dashboard ("Save as FAQ").
function takeDraft() {
  let draft = null;
  try {
    draft = JSON.parse(window.localStorage.getItem(FAQ_DRAFT_KEY) || "null");
    window.localStorage.removeItem(FAQ_DRAFT_KEY);
  } catch {
    /* no draft */
  }
  if (!draft) return;
  if (editor.categories.includes(draft.category)) $("#faqCategory").value = draft.category;
  if (editor.languages[draft.language]) $("#faqLanguage").value = draft.language;
  $("#faqQuestion").value = (draft.question || "").slice(0, 200);
  $("#faqAnswer").value = draft.answer || "";
  $("#faqPublished").checked = false;      // the editor must read it once before students see it
  $("#draftNote").hidden = false;
}

async function start() {
  editor.me = await initStaffPage("faq");
  if (!editor.me) return;
  await load();
  editor.categories.forEach((category) => $("#faqCategory").append(h("option", { value: category }, categoryName(category))));
  const filter = $("#languageFilter");
  filter.append(h("option", { value: "" }, t("All languages")));
  Object.entries(editor.languages).forEach(([code, label]) => {
    $("#faqLanguage").append(h("option", { value: code }, languageName(label)));
    filter.append(h("option", { value: code }, languageName(label)));
  });
  filter.addEventListener("change", () => { editor.language = filter.value; drawList(); });
  takeDraft();
}

start().catch((error) => showError(error.message));
