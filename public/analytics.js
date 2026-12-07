// Analytics page: numbers and charts for the chosen period.
"use strict";

const view = { me: null, days: 30, department: "", data: null };
const content = $("#content");
const errorBox = $("#pageError");

// The name of a department as people see it, in the language of the page.
function unitName(name) {
  return departmentName(view.me.departmentLabels[name] || name);
}

function scopeName() {
  if (!view.me.isAdmin) return unitName(view.me.department);
  return view.department ? unitName(view.department) : t("All departments");
}

async function load() {
  content.classList.add("is-loading");      // keep the old picture while new data loads
  try {
    const params = new URLSearchParams({ days: String(view.days) });
    if (view.department) params.set("department", view.department);
    const [data, notifications] = await Promise.all([
      api(`/api/analytics?${params}`),
      view.me.isAdmin ? api("/api/notifications") : Promise.resolve(null),
    ]);
    errorBox.hidden = true;
    draw(data, notifications);
  } catch (error) {
    if (error.status === 401) {
      window.location.href = "/department-login.html";
      return;
    }
    errorBox.textContent = t("Could not load the analytics: {error}", { error: error.message });
    errorBox.hidden = false;
  } finally {
    content.classList.remove("is-loading");
  }
}

// A department sees only its own requests, so most rows of other topics are zero: they are left
// out there. The admin's view of everything keeps them, to show what nobody asked about.
function shownCounts(list) {
  return view.me.isAdmin && !view.department ? list : list.filter((item) => item.count > 0);
}

// `name` turns the English label of a row into what the page shows (a status, a category...).
function countPanel(title, subtitle, list, firstColumn, name) {
  const rows = shownCounts(list).map((item) => ({ label: name(item.label), value: item.count }));
  return chartPanel(title, subtitle, barList(rows, { share: true }),
    dataTable([firstColumn, t("Requests")], rows.map((row) => [row.label, formatNumber(row.value)])));
}

function speedTable(firstColumn, groups, withDeadline, name) {
  const headers = [firstColumn, ...(withDeadline ? [t("Deadline")] : []), t("Resolved"), t("Average time"),
    t("Within deadline"), t("Rating")];
  return dataTable(headers, groups.map((group) => [
    name(group.label),
    ...(withDeadline ? [slaText(group.slaHours, view.me.workHours)] : []),
    formatNumber(group.resolved), formatDuration(group.averageHours), percent(group.withinSla),
    group.averageRating === null ? "–" : `${formatNumber(group.averageRating)} (${group.ratings})`]));
}

function meterTile(label, share, note) {
  const node = tile(label, percent(share), note);
  if (share !== null && share !== undefined) node.insertBefore(meter(share), node.lastChild);
  return node;
}

function lowRatingsPanel(lowRatings) {
  const body = lowRatings.length
    ? h("div", { class: "table-scroll" }, h("table", { class: "data" },
        h("thead", {}, h("tr", {}, [t("Request"), t("Department"), t("Rating"), t("Comment")].map((text) => h("th", {}, text)))),
        h("tbody", {}, lowRatings.map((item) => h("tr", {},
          h("td", {}, `#${item.id}`),
          h("td", {}, unitName(item.department)),
          h("td", {}, stars(item.rating)),
          h("td", {}, item.comment || "–"))))))
    : h("p", { class: "meta" }, t("No ratings of 1 or 2 in this period."));
  return h("section", { class: "panel" },
    h("div", { class: "panel-head" }, h("div", {}, h("h2", {}, t("Low ratings to follow up")),
      h("p", { class: "panel-sub" }, t("The newest answers that students rated 1 or 2")))),
    body);
}

// Who owns the requests of the period. A request gets an owner when somebody starts working on it.
function peoplePanel(people, unassignedOpen) {
  const note = unassignedOpen
    ? tn("{n} open request has no owner yet", "{n} open requests have no owner yet", unassignedOpen)
    : t("Every open request has an owner");
  const body = people.length
    ? h("div", { class: "table-scroll" }, dataTable(
        [t("Person"), t("Department"), t("Open"), t("Resolved"), t("Average time"), t("Within deadline"), t("Rating")],
        people.map((person) => [person.name,
          person.department ? unitName(person.department) : t("Admin"),
          formatNumber(person.open), formatNumber(person.resolved), formatDuration(person.averageHours),
          percent(person.withinSla),
          person.averageRating === null ? "–" : `${formatNumber(person.averageRating)} (${person.ratings})`]), 2))
    : h("p", { class: "meta" }, t("Nobody owns a request of this period yet."));
  return h("section", { class: "panel span-2" },
    h("div", { class: "panel-head" }, h("div", {}, h("h2", {}, t("Work by person")),
      h("p", { class: "panel-sub" }, t("Requests of this period by their owner. {note}.", { note })))),
    body);
}

function notificationStatus(status) {
  if (status === "sent") return chip(t("sent"), "chip-resolved");
  if (status === "failed") return chip(t("failed"), "chip-urgent");
  return chip(t("not sent: email is not set up"), "chip-outline");
}

function draw(data, notifications) {
  view.data = data;
  $("#csvButton").disabled = false;
  const { totals, resolution, sla, ai, satisfaction, faq } = data;
  $("#scopeText").textContent = tn("{scope} · last {n} day", "{scope} · last {n} days", data.days, { scope: scopeName() });

  const demoNote = $("#demoNote");
  demoNote.hidden = !totals.demo;
  demoNote.textContent = t("{demo} of {total} requests in this period are demo data added by scripts/seed_demo.py.",
    { demo: formatNumber(totals.demo), total: formatNumber(totals.total) });

  if (!totals.total) {
    content.replaceChildren(h("div", { class: "empty section-title" },
      t("No requests in this period yet. For a demo, run: python -m scripts.seed_demo")));
    return;
  }

  const showDepartments = view.me.isAdmin && !view.department;
  const days = data.daily.map((day) => day.date);

  const keyNumbers = h("section", { class: "tiles", "aria-label": t("Key numbers") },
    tile(t("Requests"), formatNumber(totals.total), t("{open} open · {resolved} resolved",
      { open: totals.open, resolved: totals.resolved })),
    tile(t("Average time to resolve"), formatDuration(resolution.averageHours),
      t("median {time}", { time: formatDuration(resolution.medianHours) })),
    meterTile(t("Answered within deadline"), sla.compliance, tn("{part} of {n} resolved request",
      "{part} of {n} resolved requests", sla.resolved, { part: formatNumber(sla.withinSla) })),
    tile(t("Overdue now"), formatNumber(totals.overdue), t("open, past the deadline"), totals.overdue > 0),
    tile(t("Time to first response"), formatDuration(resolution.averageFirstResponseHours), t("average, until the first answer")),
    tile(t("Student rating"), satisfaction.average === null ? "–" : `${formatNumber(satisfaction.average)} / 5`,
      tn("{n} rating · {share} of resolved requests", "{n} ratings · {share} of resolved requests", satisfaction.ratings,
        { share: percent(satisfaction.responseRate) })),
    tile(t("Reopened by students"), percent(satisfaction.reopenedShare),
      tn("{n} request came back", "{n} requests came back", satisfaction.reopened)),
    // texts nobody could understand are kept out of every other figure on this page
    totals.unclear ? tile(t("Unclear text"), formatNumber(totals.unclear),
      t("not counted above · {n} waiting for the student's explanation", { n: totals.unclearOpen })) : null);

  const perDay = chartPanel(t("Requests per day"), t("New and resolved requests, by day"),
    lineChart(days, [
      { name: t("New requests"), values: data.daily.map((day) => day.created) },
      { name: t("Resolved requests"), values: data.daily.map((day) => day.resolved) },
    ]),
    dataTable([t("Day"), t("New requests"), t("Resolved requests")],
      data.daily.map((day) => [formatDay(day.date), day.created, day.resolved])));
  perDay.classList.add("span-2");

  const speedPanel = (title, subtitle, table) => h("section", { class: "panel" },
    h("div", { class: "panel-head" }, h("div", {}, h("h2", {}, title), h("p", { class: "panel-sub" }, subtitle))),
    h("div", { class: "table-scroll" }, table));

  const ofFive = (label) => t("{rating} of 5", { rating: label });
  // the admin's view of every department: the speed of each department, a wide table, takes a whole row
  const departmentSpeed = showDepartments ? speedPanel(t("Speed by department"), t("Resolved requests in this period"),
    speedTable(t("Department"), resolution.byDepartment, false, unitName)) : null;
  if (departmentSpeed) departmentSpeed.classList.add("span-2");
  const charts = h("div", { class: "grid-2" },
    perDay,
    countPanel(t("Requests by category"), t("What students ask about"), data.byCategory, t("Category"), categoryName),
    countPanel(t("Requests by priority"), t("Final priority, from lowest to highest"), data.byPriority, t("Priority"),
      priorityName),
    // where the requests are now: in every view, the admin's too (user story 4: volume, categories,
    // priorities and processing status)
    countPanel(t("Requests by status"), t("Where the requests are now"), data.byStatus, t("Status"), statusName),
    showDepartments
      ? countPanel(t("Requests by department"), t("Responsible unit"), data.byDepartment, t("Department"), unitName)
      : countPanel(t("Requests by workflow"), t("Process chosen automatically"), data.byWorkflow, t("Workflow"), workflowName),
    countPanel(t("Requests by language"), t("Detected automatically"), data.byLanguage, t("Language"), languageName),
    chartPanel(t("Student ratings"), t("How students rated the answers, from 5 (excellent) to 1 (bad)"),
      barList(satisfaction.distribution.map((item) => ({ label: ofFive(item.label), value: item.count })), { share: true }),
      dataTable([t("Rating"), t("Students")], satisfaction.distribution.map((item) => [ofFive(item.label), item.count]))),
    lowRatingsPanel(satisfaction.lowRatings),
    speedPanel(t("Speed by priority"), t("Resolved requests against the deadline of each priority"),
      speedTable(t("Priority"), resolution.byPriority, true, priorityName)),
    departmentSpeed,
    peoplePanel(resolution.byStaff, totals.unassignedOpen));

  content.replaceChildren(keyNumbers, charts);

  content.append(
    h("h2", { class: "section-title" }, t("How the AI did in this period")),
    h("p", { class: "section-note" },
      t("Staff can move a request to another department or change its priority. A resolved request whose category was not changed counts as \"kept\".")),
    h("section", { class: "tiles", "aria-label": t("AI quality") },
      meterTile(t("Routed automatically"), ai.autoRoutedShare, t("the model was confident enough")),
      meterTile(t("Sent to manual review"), ai.manualReviewShare, t("the model was not sure")),
      meterTile(t("Category kept by staff"), ai.categoryKept,
        tn("of {n} resolved request", "of {n} resolved requests", ai.checkedRequests)),
      meterTile(t("Priority kept by staff"), ai.priorityKept,
        tn("of {n} resolved request", "of {n} resolved requests", ai.checkedRequests)),
      tile(t("Average confidence"), percent(ai.averageConfidence), ai.llmShare
        ? t("LLM second opinion: {share}", { share: percent(ai.llmShare) }) : t("of the category prediction"))));

  content.append(
    h("h2", { class: "section-title" }, t("Answers without a request: the FAQ")),
    h("p", { class: "section-note" },
      t("While a student types a request, similar FAQ answers are shown under the form. \"Solved\" counts the students who pressed \"Yes, I do not need to send a request\".")
      + (faq.demoSolved ? " " + t("{demo} of the {all} solved questions and the counters of the example answers are demo data.",
        { demo: formatNumber(faq.demoSolved), all: formatNumber(faq.solvedWithoutRequest) }) : "")),
    h("section", { class: "tiles", "aria-label": t("FAQ") },
      tile(t("Solved by the FAQ"), formatNumber(faq.solvedWithoutRequest), t("questions that needed no request, in this period")),
      meterTile(t("Share of all questions"), faq.shareOfAllQuestions, t("solved by the FAQ out of FAQ + requests")),
      tile(t("Published answers"), formatNumber(faq.published), t("on the FAQ page now"))),
    h("section", { class: "panel section-gap" },
      h("div", { class: "panel-head" }, h("div", {}, h("h2", {}, t("Most useful FAQ answers")),
        h("p", { class: "panel-sub" }, t("Counted since each answer was added, not only in this period")))),
      faq.top.length
        ? h("div", { class: "table-scroll" }, dataTable(
            [t("Question"), t("Category"), t("Language"), t("Opened"), t("Helped"), t("Did not help")],
            faq.top.map((item) => [
              item.isDemo ? [item.question, " ", chip(t("example"), "chip-outline")] : item.question,
              categoryName(item.category), languageName(item.language),
              formatNumber(item.views), formatNumber(item.helped), formatNumber(item.didNotHelp)]), 3))
        : h("p", { class: "meta" }, t("No published answers yet. Add them on the FAQ page of the desk."))));

  if (notifications) {
    content.append(
      h("h2", { class: "section-title" }, t("Latest notifications")),
      h("p", { class: "section-note" },
        t("Every email the system sends is logged here. Without SMTP settings in .env nothing is sent, but you can still see what would have gone out.")),
      h("section", { class: "panel section-gap" },
        notifications.length
          ? h("div", { class: "table-scroll" }, h("table", { class: "data" },
              h("thead", {}, h("tr", {}, [t("Time"), t("To"), t("Subject"), t("Status")].map((text) => h("th", {}, text)))),
              h("tbody", {}, notifications.map((item) => h("tr", {},
                h("td", {}, formatDateTime(item.at)), h("td", {}, item.recipient),
                h("td", {}, item.subject), h("td", {}, notificationStatus(item.status)))))))
          : h("p", { class: "meta" }, t("No notifications yet. They appear when a real (not demo) request is sent."))));
  }
}

/* ---- the same figures as a CSV file for Excel --------------------------------------------
   Built from the data the page shows, so the numbers are the same. Russian and Kazakh Excel
   read ";" between columns and "," in numbers, English Excel "," and ".". The BOM at the start
   tells Excel that the file is UTF-8, so Cyrillic is not garbled. Times are in hours, shares in %.
   Not in the file: comments of students and email addresses (they are personal data). */
const CSV_SEPARATOR = LANG === "en" ? "," : ";";

function csvNumber(value) {
  if (value === null || value === undefined) return "";
  return LANG === "en" ? String(value) : String(value).replace(".", ",");
}

function csvPercent(share) {
  return share === null || share === undefined ? "" : `${Math.round(share * 100)}%`;
}

// A text that starts with "=", "+", "-" or "@" would run in Excel as a formula: it gets a "'" first.
function csvCell(value) {
  let text = value === null || value === undefined ? "" : String(value);
  if (typeof value === "string" && /^[=+\-@\t\r]/.test(text)) text = `'${text}`;
  return text.includes(CSV_SEPARATOR) || /["\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

// Blocks like the panels of the page: a title, the column names, the rows; an empty line between.
function csvBlocks(data) {
  const { totals, resolution, sla, ai, satisfaction, faq } = data;
  const showDepartments = view.me.isAdmin && !view.department;
  const hours = (label) => t("{name}, hours", { name: label });
  const blocks = [[["Helping Desk"],
    [tn("{scope} · last {n} day", "{scope} · last {n} days", data.days, { scope: scopeName() })],
    [t("Generated {date}", { date: formatDateTime(data.generatedAt) })]]];
  const block = (title, headers, rows) => blocks.push([[title], headers, ...rows]);
  const counts = (title, firstColumn, list, name) =>
    block(title, [firstColumn, t("Requests")], shownCounts(list).map((item) => [name(item.label), item.count]));
  const speed = (title, firstColumn, groups, withDeadline, name) => block(title,
    [firstColumn, ...(withDeadline ? [t("Deadline")] : []), t("Resolved"), hours(t("Average time")),
      t("Within deadline"), t("Rating"), t("Number of ratings")],
    groups.map((group) => [name(group.label), ...(withDeadline ? [slaText(group.slaHours, view.me.workHours)] : []), group.resolved,
      csvNumber(group.averageHours), csvPercent(group.withinSla), csvNumber(group.averageRating), group.ratings]));

  block(t("Key numbers"), [t("Indicator"), t("Value")], [
    [t("Requests"), totals.total],
    [t("Open"), totals.open],
    [t("Resolved"), totals.resolved],
    [hours(t("Average time to resolve")), csvNumber(resolution.averageHours)],
    [hours(t("Median time to resolve")), csvNumber(resolution.medianHours)],
    [t("Answered within deadline"), csvPercent(sla.compliance)],
    [t("Overdue now"), totals.overdue],
    [hours(t("Time to first response")), csvNumber(resolution.averageFirstResponseHours)],
    [t("Student rating"), csvNumber(satisfaction.average)],
    [t("Number of ratings"), satisfaction.ratings],
    [t("Reopened by students"), csvPercent(satisfaction.reopenedShare)],
    ...(totals.unclear ? [[t("Unclear text"), totals.unclear]] : []),
    [t("Routed automatically"), csvPercent(ai.autoRoutedShare)],
    [t("Sent to manual review"), csvPercent(ai.manualReviewShare)],
    [t("Category kept by staff"), csvPercent(ai.categoryKept)],
    [t("Priority kept by staff"), csvPercent(ai.priorityKept)],
    [t("Average confidence"), csvPercent(ai.averageConfidence)],
    [t("Solved by the FAQ"), faq.solvedWithoutRequest],
    [t("Share of all questions"), csvPercent(faq.shareOfAllQuestions)],
    [t("Published answers"), faq.published],
  ]);
  block(t("Requests per day"), [t("Day"), t("New requests"), t("Resolved requests")],
    data.daily.map((day) => [day.date, day.created, day.resolved]));
  counts(t("Requests by category"), t("Category"), data.byCategory, categoryName);
  counts(t("Requests by priority"), t("Priority"), data.byPriority, priorityName);
  counts(t("Requests by status"), t("Status"), data.byStatus, statusName);
  if (showDepartments) counts(t("Requests by department"), t("Department"), data.byDepartment, unitName);
  else counts(t("Requests by workflow"), t("Workflow"), data.byWorkflow, workflowName);
  counts(t("Requests by language"), t("Language"), data.byLanguage, languageName);
  block(t("Student ratings"), [t("Rating"), t("Students")],
    satisfaction.distribution.map((item) => [Number(item.label), item.count]));
  block(t("Low ratings to follow up"), [t("Request"), t("Department"), t("Rating")],
    satisfaction.lowRatings.map((item) => [`#${item.id}`, unitName(item.department), item.rating]));
  speed(t("Speed by priority"), t("Priority"), resolution.byPriority, true, priorityName);
  if (showDepartments) speed(t("Speed by department"), t("Department"), resolution.byDepartment, false, unitName);
  block(t("Work by person"), [t("Person"), t("Department"), t("Open"), t("Resolved"), hours(t("Average time")),
    t("Within deadline"), t("Rating"), t("Number of ratings")],
    resolution.byStaff.map((person) => [person.name, person.department ? unitName(person.department) : t("Admin"),
      person.open, person.resolved, csvNumber(person.averageHours), csvPercent(person.withinSla),
      csvNumber(person.averageRating), person.ratings]));
  block(t("Most useful FAQ answers"), [t("Question"), t("Category"), t("Language"), t("Opened"), t("Helped"),
    t("Did not help")],
    faq.top.map((item) => [item.question, categoryName(item.category), languageName(item.language),
      item.views, item.helped, item.didNotHelp]));
  return blocks;
}

function csvText(data) {
  return csvBlocks(data).map((rows) => rows.map((row) => row.map(csvCell).join(CSV_SEPARATOR)).join("\r\n"))
    .join("\r\n\r\n") + "\r\n";
}

function downloadCsv() {
  const data = view.data;
  const unit = view.department ? `-${view.department.replace(/[^A-Za-z0-9]+/g, "-")}` : "";
  const file = new Blob(["\ufeff" + csvText(data)], { type: "text/csv;charset=utf-8" });
  const link = h("a", { href: URL.createObjectURL(file),
    download: `helping-desk-analytics${unit}-${data.generatedAt.slice(0, 10)}-${data.days}d.csv` });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 10000);
}

async function start() {
  view.me = await initStaffPage("analytics");
  if (!view.me) return;

  const departmentFilter = $("#departmentFilter");
  if (view.me.isAdmin) {
    departmentFilter.hidden = false;
    view.me.departments.forEach((name) =>
      departmentFilter.append(h("option", { value: name }, unitName(name))));
    departmentFilter.addEventListener("change", () => { view.department = departmentFilter.value; load(); });
  }
  $("#csvButton").addEventListener("click", downloadCsv);
  $("#periodFilter").addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    view.days = Number(button.dataset.value);
    $("#periodFilter").querySelectorAll("button").forEach((b) =>
      b.setAttribute("aria-pressed", String(b === button)));
    load();
  });
  await load();
}

start().catch((error) => {
  errorBox.textContent = error.message;
  errorBox.hidden = false;
});
