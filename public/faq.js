// FAQ page: answers by department, with a search by similar wording. The answers are in the
// language of the site; the language menu at the top changes both.
"use strict";

const contentBox = $("#faqContent");
const searchBox = $("#faqSearch");
const errorLine = $("#pageError");
const SEARCH_DELAY_MS = 350;

const page = { articles: [], labels: {}, categories: [], language: "en", minChars: 12 };
let searchTimer = null;
let searchRun = 0;

// The answers in the language of the page; English ones while there are none in it yet.
function answersLanguage(available) {
  if (available.includes(LANG)) return LANG;
  return available.includes("en") ? "en" : available[0];
}

function drawByCategory() {
  const mine = page.articles.filter((article) => article.language === page.language);
  if (!mine.length) {
    contentBox.replaceChildren(h("p", { class: "note" }, t("There are no answers yet. Send a request and the desk will help you.")));
    return;
  }
  contentBox.replaceChildren(...page.categories
    .filter((category) => mine.some((article) => article.category === category))
    .map((category) => h("section", { class: "faq-group" },
      h("h2", {}, departmentName(page.labels[category] || category)),
      h("div", { class: "faq-list" },
        mine.filter((article) => article.category === category).map((article) => faqItem(article, "faq"))))));
}

async function search(text) {
  const run = ++searchRun;
  let found;
  try {
    found = await api("/api/faq/suggest", { method: "POST", body: { text, limit: 8 } });
  } catch (error) {
    if (run === searchRun) errorLine.textContent = error.message;
    return;
  }
  if (run !== searchRun) return;        // the student has typed more since: a newer search is on its way
  errorLine.textContent = "";
  contentBox.replaceChildren(found.length
    ? h("section", { class: "faq-group" },
        h("h2", {}, t("Most similar answers")),
        h("div", { class: "faq-list" }, found.map((article) => faqItem(article, "faq"))))
    : h("p", { class: "note" }, t("Nothing similar found. Try other words, or send a request and the desk will help you.")));
}

searchBox.addEventListener("input", () => {
  clearTimeout(searchTimer);
  const text = searchBox.value.trim();
  if (text.length < page.minChars) {
    searchRun += 1;
    errorLine.textContent = "";
    drawByCategory();
    return;
  }
  searchTimer = setTimeout(() => search(text), SEARCH_DELAY_MS);
});

async function start() {
  initStudentNav("faq");
  const data = await api("/api/faq");
  page.articles = data.articles;
  page.labels = data.categoryLabels;
  page.categories = data.categories;
  page.minChars = data.minChars;
  $("#demoNote").hidden = !data.articles.some((article) => article.isDemo);

  const available = Object.keys(data.languages).filter((code) =>
    data.articles.some((article) => article.language === code));
  if (available.length) page.language = answersLanguage(available);
  drawByCategory();
}

start().catch((error) => { errorLine.textContent = error.message; });
