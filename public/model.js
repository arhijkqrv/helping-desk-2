// AI model page: try the model, see how it works and how good it is.
"use strict";

const content = $("#content");
const errorBox = $("#pageError");
let modelInfo = null;

function wide(node) {
  node.classList.add("span-2");
  return node;
}

function panel(title, subtitle, ...body) {
  return h("section", { class: "panel" },
    h("div", { class: "panel-head" },
      h("div", {}, h("h2", {}, title), subtitle ? h("p", { class: "panel-sub" }, subtitle) : null)),
    ...body);
}

const languageOfCode = (code) => languageName(LANGUAGE_LABELS[code] || code);

/* ------------------------------------------------------------- try the model */
function drawResult(result) {
  const raised = result.priority !== result.model_priority;
  const rows = Object.entries(result.probabilities)
    .sort((a, b) => b[1] - a[1])
    .map(([label, value]) => ({ label: categoryName(label), value }));

  const reviewNote = result.needs_review
    ? h("p", { class: "banner info" },
        t("The model is only {confidence} sure, below the {threshold} threshold: this request would go to {department} for a manual check instead of being routed automatically.",
          { confidence: percent(result.confidence), threshold: percent(result.threshold),
            department: departmentName(result.departmentLabel) }))
    : null;
  const unclearNote = result.unclear
    ? h("p", { class: "banner" },
        t("This text does not look like real words. A student would be asked to describe the problem before sending; sent anyway, the request waits for the explanation and the model's answer below is not used."))
    : null;
  $("#tryResult").replaceChildren(...[
    unclearNote,
    reviewNote,
    h("div", { class: "result-grid" },
      h("dl", { class: "kv" },
        h("dt", {}, t("Category")),
        h("dd", {}, chip(categoryName(result.category), "chip-purple"),
          t("{confidence} confident", { confidence: percent(result.confidence) })),
        h("dt", {}, t("Priority")),
        h("dd", {}, priorityChip(result.priority), raised
          ? t("raised by the rules (the model alone said {priority})", { priority: priorityName(result.model_priority) })
          : t("from the model")),
        h("dt", {}, t("Why")),
        h("dd", {}, result.signals.length
          ? result.signals.map((signal) => chip(signalName(signal), "chip-outline")) : t("from the text alone: no urgency rule applied")),
        h("dt", {}, t("Sent to")), h("dd", {}, departmentName(result.departmentLabel)),
        h("dt", {}, t("Workflow")), h("dd", {}, t("{workflow} · answer within {time}",
          { workflow: workflowName(result.workflowLabel), time: slaText(result.sla_hours, modelInfo && modelInfo.workHours) })),
        h("dt", {}, t("Language")), h("dd", {}, languageName(result.languageLabel)),
        h("dt", {}, t("Key words")),
        h("dd", {}, result.keywords.length ? result.keywords.map((word) => chip(word, "chip-outline")) : "–")),
      h("div", {},
        h("h2", {}, t("Probability of each category")),
        h("p", { class: "panel-sub" }, t("The model's answer is highlighted")),
        h("div", { class: "section-gap" }),
        barList(rows, { format: percent, max: 1, highlight: categoryName(result.category) }))),
  ].filter(Boolean));
}

$("#tryForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const message = $("#tryMessage");
  message.textContent = "";
  const text = $("#tryText").value.trim();
  if (!text) {
    message.textContent = t("Type a request first.");
    return;
  }
  try {
    drawResult(await api("/api/model/classify", { method: "POST", body: { text } }));
  } catch (error) {
    message.textContent = error.message;
  }
});

/* ---------------------------------------------------------------- model card */
// Precision, recall and F1 of every class, with its name in the language of the page.
function classTable(firstColumn, perClass, countColumn, name) {
  return dataTable([firstColumn, t("Precision"), t("Recall"), "F1", countColumn], perClass.map((row) =>
    [name(row.label), percent(row.precision), percent(row.recall), percent(row.f1), row.support]));
}

function drawModel(info) {
  const m = info.metrics;
  if (!m) {
    content.replaceChildren(h("div", { class: "empty section-title" },
      t("No quality report yet. Run: python -m ml.train")));
    return;
  }
  const category = m.category.test;
  const routed = m.category.test_selective;
  const alone = m.priority.test.model_only;
  const withRules = m.priority.test.model_plus_rules;
  const chosen = m.model_comparison_dev.find((row) => row.key === m.model.key && row.C === m.model.C
    && (row.survey_weight || 0) === (m.model.survey_weight || 0));
  const comparisonLabel = (row) => row.title + (row.C ? ` (C=${row.C})` : "")
    + (row.survey_weight ? t(", real ×{n}", { n: row.survey_weight }) : "");

  const trainedOn = m.data.survey_train_size
    ? t("Category is predicted by \"{model}\", trained on synthetic sentences and {n} real questions of students.",
      { model: m.model.title, n: formatNumber(m.data.survey_train_size) })
    : t("Category is predicted by \"{model}\", trained on synthetic sentences.", { model: m.model.title });
  const unsure = info.llmEnabled
    ? t("Responsible unit follows the category. If the model is less than {threshold} sure, the LLM ({model}) gives a second opinion.",
      { threshold: percent(info.threshold), model: info.llmModel })
    : t("Responsible unit follows the category. If the model is less than {threshold} sure, the request goes to Student Support for a manual check.",
      { threshold: percent(info.threshold) });
  const steps = h("ol", { class: "steps" },
    h("li", {}, t("The description is checked: a text that does not look like real words goes back to the student.")),
    h("li", {}, t("Language is detected: English, Russian or Kazakh.")),
    h("li", {}, trainedOn),
    h("li", {}, t("Priority comes from a second model; urgency rules (safety, deadlines) can raise it but never lower it.")),
    h("li", {}, unsure),
    h("li", {}, t("Workflow and deadline are set from the priority: {deadlines}.", {
      deadlines: info.priorities.map((p) => `${priorityName(p)}: ${slaText(info.slaHours[p], info.workHours)}`).join(", ") })));

  content.replaceChildren(
    h("h2", { class: "section-title" }, t("How a request is processed")),
    h("div", { class: "grid-2" },
      panel(t("Pipeline"), info.llmEnabled ? t("Local model + LLM second opinion") : t("Local model only (no API key set)"), steps),
      panel(t("Workflows"), t("Chosen automatically for every request"),
        ...Object.values(info.workflows).map((flow) => h("div", { class: "section-gap" },
          h("strong", {}, flow.label), h("p", { class: "panel-sub" }, flow.description),
          h("ul", { class: "steps" }, flow.actions.map((action) => h("li", {}, action)))))),
      wide(panel(t("What the system does by itself"), t("Workflow automation: nobody has to start these actions"),
        h("div", { class: "table-scroll" },
          dataTable([t("When"), t("Then")], info.automations.map((rule) => [rule.when, rule.then]), 2))))),

    m.survey ? surveySection(m.survey) : null,
    info.textCheck ? textCheckSection(info.textCheck) : null,

    h("h2", { class: "section-title" }, t("Quality on hand-written requests the model has never seen")),
    h("p", { class: "section-note" },
      t("Measured on {n} hand-written requests that were never used for training or tuning. On the development set, which was used to choose the model, category accuracy is {accuracy}.",
        { n: category.n, accuracy: percent(m.category.dev.accuracy) })),
    h("section", { class: "tiles", "aria-label": t("Test results") },
      tile(t("Category accuracy"), percent(category.accuracy),
        t("95% interval {low}–{high} · macro-F1 {f1}", { low: percent(category.accuracy_ci95[0]),
          high: percent(category.accuracy_ci95[1]), f1: formatNumber(category.macro_f1) })),
      tile(t("Routed automatically"), percent(routed.auto_routed_share),
        t("with accuracy {accuracy}; the rest goes to a person", { accuracy: percent(routed.auto_routed_accuracy) })),
      tile(t("Priority within one level"), percent(withRules.within_one_level),
        t("exact match {share}", { share: percent(withRules.accuracy) })),
      tile(t("Urgent requests caught"), percent(withRules.urgent.recall),
        t("{share} without the rules · {n} urgent requests in the test",
          { share: percent(alone.urgent.recall), n: withRules.urgent.support })),
      tile(t("Language detected"), percent(m.language.test.accuracy), t("English, Russian, Kazakh"))),

    h("div", { class: "grid-2" },
      wide(chartPanel(t("Category: where the model is wrong"), t("Test set. Rows: correct answer. Columns: model's answer."),
        heatmap(category.labels.map(categoryName), category.confusion_matrix, t("Correct"), t("Model")),
        classTable(t("Category"), category.per_class, t("Requests"), categoryName))),
      chartPanel(t("Priority: where the model is wrong"), t("Test set, model + rules. Rows: correct. Columns: model's answer."),
        heatmap(withRules.labels.map(priorityName), withRules.confusion_matrix, t("Correct"), t("Model")),
        classTable(t("Priority"), withRules.per_class, t("Requests"), priorityName)),
      panel(t("What the urgency rules add"), t("Priority on the test set"),
        h("div", { class: "table-scroll" }, dataTable([t("Measure"), t("Model alone"), t("Model + rules")], [
          [t("Exact priority"), percent(alone.accuracy), percent(withRules.accuracy)],
          [t("Within one level"), percent(alone.within_one_level), percent(withRules.within_one_level)],
          [t("Urgent marked Urgent"), percent(alone.urgent.recall), percent(withRules.urgent.recall)],
          [t("Urgent marked High or Urgent"), percent(alone.urgent.marked_high_or_urgent), percent(withRules.urgent.marked_high_or_urgent)],
        ]))),
      chartPanel(t("Category accuracy by language"), t("Test set, 36 requests per language"),
        barList(Object.entries(category.by_language).map(([code, row]) =>
          ({ label: languageOfCode(code), value: row.accuracy })),
          { format: percent, max: 1 }),
        dataTable([t("Language"), t("Accuracy"), t("Requests")], Object.entries(category.by_language).map(([code, row]) =>
          [languageOfCode(code), percent(row.accuracy), row.n])))),

    h("h2", { class: "section-title" }, t("How the model was chosen")),
    h("div", { class: "grid-2" },
      chartPanel(t("Models compared"), t("Macro-F1 on the development set; the chosen model is highlighted"),
        barList(m.model_comparison_dev.map((row) => ({ label: comparisonLabel(row), value: row.dev_macro_f1 })),
          { format: percent, max: 1, highlight: chosen ? comparisonLabel(chosen) : undefined }),
        dataTable([t("Model"), t("Accuracy"), "Macro-F1"], m.model_comparison_dev.map((row) =>
          [comparisonLabel(row), percent(row.dev_accuracy), percent(row.dev_macro_f1)]))),
      panel(t("Confidence threshold"),
        t("Requests below {threshold} confidence go to manual review (development set)", { threshold: percent(m.threshold.value) }),
        h("div", { class: "table-scroll" }, thresholdTable(m.threshold)))),

    h("h2", { class: "section-title" }, t("Training data")),
    h("div", { class: "grid-3" },
      countList(t("By language"), t("Language"), m.data.by_language, languageOfCode),
      countList(t("By category"), t("Category"), m.data.by_category, categoryName),
      countList(t("By priority"), t("Priority"), m.data.by_priority, priorityName)),
    h("p", { class: "section-note" }, trainingNote(m)));
}

// "5 730 synthetic examples + 300 real questions of students (each counted 3×) · trained ..."
function trainingNote(m) {
  const parts = [t("{n} synthetic examples", { n: formatNumber(m.data.synthetic_size) })];
  if (m.data.survey_train_size) {
    parts.push(t("{n} real questions of students (each counted {weight}×)",
      { n: formatNumber(m.data.survey_train_size), weight: m.model.survey_weight }));
  }
  if (m.data.feedback_size) parts.push(t("{n} staff corrections", { n: formatNumber(m.data.feedback_size) }));
  return parts.join(" + ") + " · "
    + t("trained {date} · scikit-learn {version}", { date: formatDateTime(m.trained_at), version: m.sklearn_version });
}

// The "does this look like real words?" check (app/ai/quality.py, built by ml/letter_pairs.py).
function textCheckSection(check) {
  const share = (part, whole) => percent(whole ? part / whole : null);
  return h("div", {},
    h("h2", { class: "section-title" }, t("Check for text that is not real words")),
    h("p", { class: "section-note" },
      t("Before a request is sent, its description is compared with {pairs} letter pairs counted in {texts} real texts in English, Russian and Kazakh. Keyboard mashing is full of pairs that real words almost never have. The threshold ({threshold}) was chosen so that no question of the development set is refused; the other numbers come from texts that were never used for it.",
        { pairs: formatNumber(check.letterPairs), texts: formatNumber(check.learnedFrom), threshold: formatNumber(check.threshold) })),
    h("section", { class: "tiles", "aria-label": t("Results of the text check") },
      tile(t("Real questions refused"), t("{part} of {all}", { part: check.test.refused, all: formatNumber(check.test.real) }),
        t("never seen before ({share}); development set: {part} of {all}", {
          share: share(check.test.refused, check.test.real), part: check.dev.refused, all: check.dev.real }),
        check.test.refused > 0),
      tile(t("Nonsense caught"), t("{part} of {all}", { part: formatNumber(check.nonsense.caught), all: formatNumber(check.nonsense.made) }),
        t("{share}% of made-up keyboard mashing and random letters",
          { share: formatNumber(100 * check.nonsense.caught / check.nonsense.made, { maximumFractionDigits: 1 }) })),
      tile(t("Nonsense missed"), formatNumber(check.nonsense.made - check.nonsense.caught),
        check.nonsense.missed.length ? t("for example “{text}”", { text: check.nonsense.missed[0] }) : t("none"))));
}

// Real questions of students from the university's survey (ml/survey.py).
function surveySection(survey) {
  const now = survey.test;
  const before = survey.without_real_questions.test;
  const alarms = (survey.priority_shares.High || 0) + (survey.priority_shares.Urgent || 0);
  return h("div", {},
    h("h2", { class: "section-title" }, t("Quality on real questions of students")),
    h("p", { class: "section-note" },
      t("{all} questions from a survey of {students} students. Every student's questions went into one part only: {train} for training, {dev} for choosing the model, {test} for this test. The categories of the questions were set by hand by an AI assistant and still have to be checked by the team.", {
        all: formatNumber(survey.sizes.train + survey.sizes.dev + survey.sizes.test),
        students: survey.respondents.train + survey.respondents.dev + survey.respondents.test,
        train: survey.sizes.train, dev: survey.sizes.dev, test: survey.sizes.test })),
    h("section", { class: "tiles", "aria-label": t("Results on real questions") },
      tile(t("Category accuracy"), percent(now.accuracy),
        t("95% interval {low}–{high} · macro-F1 {f1}", { low: percent(now.accuracy_ci95[0]),
          high: percent(now.accuracy_ci95[1]), f1: formatNumber(now.macro_f1) })),
      tile(t("Without the real questions"), percent(before.accuracy),
        t("the same model trained on synthetic sentences only")),
      tile(t("Routed automatically"), percent(survey.test_selective.auto_routed_share),
        t("with accuracy {accuracy}; the rest goes to a person", { accuracy: percent(survey.test_selective.auto_routed_accuracy) })),
      tile(t("Marked High or Urgent"), percent(alarms), t("these are ordinary questions: the lower, the fewer false alarms"))),
    h("div", { class: "grid-2" },
      chartPanel(t("Real questions: accuracy by language"), t("Test part, {n} questions", { n: now.n }),
        barList(Object.entries(now.by_language).map(([code, row]) => ({ label: languageOfCode(code), value: row.accuracy })),
          { format: percent, max: 1 }),
        dataTable([t("Language"), t("Accuracy"), t("Questions")], Object.entries(now.by_language).map(([code, row]) =>
          [languageOfCode(code), percent(row.accuracy), row.n]))),
      chartPanel(t("Real questions: where the model is wrong"), t("Rows: correct answer. Columns: model's answer."),
        heatmap(now.labels.map(categoryName), now.confusion_matrix, t("Correct"), t("Model")),
        classTable(t("Category"), now.per_class, t("Questions"), categoryName))));
}

function thresholdTable(threshold) {
  const table = dataTable([t("Threshold"), t("Routed automatically"), t("Accuracy of those")],
    threshold.dev_table.map((row) => [percent(row.threshold), percent(row.coverage), percent(row.accuracy)]));
  threshold.dev_table.forEach((row, index) => {
    if (row.threshold === threshold.value) table.tBodies[0].rows[index].classList.add("chosen");
  });
  return table;
}

function countList(title, column, counts, name) {
  const rows = Object.entries(counts).map(([label, value]) => ({ label: name(label), value }));
  return chartPanel(title, t("Training examples"), barList(rows, { share: true }),
    dataTable([column, t("Examples")], rows.map((row) => [row.label, formatNumber(row.value)])));
}

async function start() {
  const me = await initStaffPage("model");
  if (!me) return;
  modelInfo = await api("/api/model");
  drawModel(modelInfo);
}

start().catch((error) => {
  errorBox.textContent = error.message;
  errorBox.hidden = false;
});
