// Confirmation page: shows the tracking code and where the request was sent.
"use strict";

const code = new URLSearchParams(window.location.search).get("code");

function showFallback() {
  $("#fallback").hidden = false;
}

function describeRoute(request) {
  const department = departmentName(request.departmentLabel);
  if (request.needsReview) {
    return t("{department} — a person will check which department should handle it", { department });
  }
  return department;
}

async function load() {
  initStudentNav();
  if (!code) return showFallback();
  let request;
  try {
    request = await api(`/api/track/${encodeURIComponent(code)}`);
  } catch {
    return showFallback();
  }
  $("#code").textContent = request.trackingCode;
  $("#subjectText").textContent = request.subject;
  $("#trackLink").href = `/track.html?code=${encodeURIComponent(request.trackingCode)}`;
  if (request.unclear) {
    // the description was not understood: nothing is decided yet, the student explains first
    $("#routedTo").textContent = t("Not sent to a department yet: we could not understand the description");
    $("#expected").textContent = t("after you describe the problem on the request page");
    $("#unclearNote").hidden = false;
    $("#trackLink").textContent = t("Describe the problem");
  } else {
    // the student sees when the answer comes, not the internal priority: "Low" reads as "you do not matter"
    $("#routedTo").textContent = describeRoute(request);
    // the date, not "within 24 hours": days off do not count, so on a Friday 24 hours end on Monday
    $("#expected").textContent = t("by {date}", { date: formatDateTime(request.dueAt) });
    const note = deadlineNote(request);
    if (note) $("#expected").append(h("span", { class: "fact-note" }, note));
  }
  $("#details").hidden = false;
  $("#filesNote").hidden = new URLSearchParams(window.location.search).get("files") !== "failed";

  $("#copyBtn").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(request.trackingCode);
      $("#copyBtn").textContent = t("Copied");
    } catch {
      $("#copyBtn").textContent = t("Select and copy the code");
    }
  });
}

load();
