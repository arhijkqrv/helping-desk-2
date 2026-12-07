// Routing rules (admins only): which department gets which category, how the departments
// are called and when a request goes to a person first. User story 3.
"use strict";

const routingForm = $("#routingForm");
const errorBox = $("#pageError");
const saveMessage = $("#saveMessage");
const page = { me: null, data: null };

function showError(message) {
  errorBox.textContent = message;
  errorBox.hidden = false;
}

function departmentSelect(id, value, label) {
  return h("select", { id, "aria-label": label },
    page.data.departments.map((department) =>
      h("option", { value: department.name, selected: department.name === value }, departmentName(department.label))));
}

function draw(data) {
  page.data = data;
  $("#rulesBody").replaceChildren(...data.rules.map((rule, index) =>
    h("tr", {},
      h("th", { scope: "row" }, categoryName(rule.category)),
      h("td", {}, departmentSelect(`rule-${index}`, rule.department,
        t("Department for {category}", { category: categoryName(rule.category) }))))));
  $("#namesBox").replaceChildren(...data.departments.map((department, index) =>
    h("div", { class: "name-row" },
      h("label", { for: `name-${index}` }, categoryName(department.name)),
      h("input", { id: `name-${index}`, type: "text", maxlength: 40, value: department.label,
        placeholder: department.defaultLabel }))));
  $("#triageSelect").replaceChildren(...data.departments.map((department) =>
    h("option", { value: department.name, selected: department.name === data.triageDepartment },
      departmentName(department.label))));

  const threshold = data.threshold;
  const input = $("#thresholdInput");
  input.min = Math.round(threshold.min * 100);
  input.max = Math.round(threshold.max * 100);
  input.value = Math.round(threshold.effective * 100);
  $("#useTrained").checked = threshold.override === null;
  input.disabled = threshold.override === null;
  $("#useTrainedText").textContent = t("Use the value chosen during training ({value})", { value: percent(threshold.trained) });
  $("#thresholdNote").textContent = t("Higher: fewer mistakes in automatic routing, but more requests wait for a person.");
  $("#updatedText").textContent = data.updatedAt
    ? t("Last changed by {name}, {date}", { name: data.updatedBy, date: formatDateTime(data.updatedAt) })
    : t("Default rules: nobody has changed them yet.");
}

$("#useTrained").addEventListener("change", (event) => {
  $("#thresholdInput").disabled = event.target.checked;
  if (event.target.checked) $("#thresholdInput").value = Math.round(page.data.threshold.trained * 100);
});

routingForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  saveMessage.textContent = "";
  saveMessage.className = "form-message";
  clearFields(routingForm);
  const useTrained = $("#useTrained").checked;
  const percentValue = Number($("#thresholdInput").value);
  const { min, max } = page.data.threshold;
  if (!useTrained && !(percentValue >= min * 100 && percentValue <= max * 100)) {
    markField($("#thresholdInput"), t("Enter a number from {min} to {max}.", { min: Math.round(min * 100), max: Math.round(max * 100) }));
    return;
  }
  const body = {
    rules: Object.fromEntries(page.data.rules.map((rule, index) => [rule.category, $(`#rule-${index}`).value])),
    labels: Object.fromEntries(page.data.departments.map((department, index) =>
      [department.name, $(`#name-${index}`).value.trim()])),
    triageDepartment: $("#triageSelect").value,
    threshold: useTrained ? null : percentValue / 100,
  };
  const button = $("#saveButton");
  button.disabled = true;
  try {
    draw(await api("/api/routing", { method: "PUT", body }));
    saveMessage.textContent = t("Saved. New requests follow these rules.");
    saveMessage.className = "form-message ok";
  } catch (error) {
    saveMessage.textContent = error.message;
  }
  button.disabled = false;
});

$("#tryButton").addEventListener("click", async () => {
  const text = $("#tryText").value.trim();
  const result = $("#tryResult");
  if (!text) {
    result.textContent = t("Type a request first.");
    return;
  }
  try {
    const answer = await api("/api/model/classify", { method: "POST", body: { text } });
    if (answer.unclear) {
      result.replaceChildren(h("strong", {}, t("Unclear text")), " — ",
        t("this does not look like real words: the student is asked to describe the problem first."));
      return;
    }
    const values = { confidence: percent(answer.confidence), category: categoryName(answer.category),
      priority: priorityName(answer.priority) };
    result.replaceChildren(
      h("strong", {}, departmentName(answer.departmentLabel)), " — ",
      answer.needs_review
        ? t("the AI is only {confidence} sure (best guess: {category}), so a person checks it first.", values)
        : t("category {category}, {confidence} sure, priority {priority}.", values));
  } catch (error) {
    result.textContent = error.message;
  }
});

async function start() {
  page.me = await initStaffPage("routing");
  if (!page.me) return;
  if (!page.me.isAdmin) {
    window.location.href = "/dashboard.html";        // the server refuses this page to others anyway
    return;
  }
  draw(await api("/api/routing"));
}

start().catch((error) => showError(error.message));
