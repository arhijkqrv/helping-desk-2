// My requests: everything the signed-in student sent, with a filter by status and an order.
"use strict";

let allRequests = [];

// Which requests each choice of the "Show" menu keeps.
const SHOW = {
  all: () => true,
  open: (item) => item.status !== "Resolved",
  waiting: (item) => item.waitingForStudent,
  resolved: (item) => item.status === "Resolved",
};

function requestItem(item) {
  let hint = null;
  if (item.unread) hint = chip(t("New answer"), "chip-alert");          // the department answered since the last visit
  else if (item.waitingForStudent && item.unclear) hint = chip(t("Please describe the problem"), "chip-alert");
  else if (item.waitingForStudent) hint = chip(t("The desk is waiting for your answer"), "chip-alert");
  return h("a", { class: "my-item", href: `/track.html?code=${encodeURIComponent(item.trackingCode)}` },
    h("div", { class: "my-item-head" }, h("strong", {}, item.subject), statusChip(item.status)),
    hint ? h("div", {}, hint) : null,
    h("div", { class: "meta" }, t("ID {code} · sent {date} · {department}", { code: item.trackingCode,
      date: formatDateTime(item.createdAt), department: departmentName(item.departmentLabel) })));
}

function drawList() {
  const show = SHOW[$("#showFilter").value];
  const newestFirst = $("#sortOrder").value === "newest";
  const items = allRequests.filter(show).sort((a, b) =>
    newestFirst ? b.createdAt.localeCompare(a.createdAt) : a.createdAt.localeCompare(b.createdAt));
  $("#listCount").textContent = t("{shown} of {all}", { shown: items.length, all: allRequests.length });
  $("#requestList").replaceChildren(...(items.length
    ? items.map(requestItem)
    : [h("p", { class: "note" }, t("No requests match this choice."))]));
}

async function start() {
  const me = await initStudentNav("mine");
  if (!me.loggedIn) {
    window.location.href = studentLoginLink();
    return;
  }
  $("#whoText").textContent = t("{name}, here is everything you sent to the help desk.", { name: me.name });
  allRequests = await api("/api/student/requests");
  if (!allRequests.length) {
    $("#requestList").replaceChildren(h("p", { class: "note" }, t("You have not sent any requests yet."), " ",
      h("a", { href: "/" }, t("Send a request"))));
    return;
  }
  $("#listTools").hidden = false;
  $("#showFilter").addEventListener("change", drawList);
  $("#sortOrder").addEventListener("change", drawList);
  drawList();
}

start().catch((error) => { $("#pageError").textContent = error.message; });
