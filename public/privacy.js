// Privacy notice: the parts that depend on the settings are filled in from the server,
// so the text always matches what the system really does.
"use strict";

initStudentNav();
api("/api/config").then((config) => {
  const privacy = config.privacy;
  $("#draftNote").hidden = !config.demoMode;
  $("#llmNote").hidden = !privacy.llmEnabled;
  $("#googleNote").hidden = !privacy.googleEnabled;
  $("#retentionNote").textContent = privacy.retentionDays
    ? tn("{n} day after your request is resolved, your name, email and texts are removed; only anonymous statistics stay.",
      "{n} days after your request is resolved, your name, email and texts are removed; only anonymous statistics stay.",
      privacy.retentionDays)
    : t("It is kept until you ask to delete it.");
  if (privacy.contact) {
    $("#contactNote").replaceChildren(t("Write to the help desk administrator:"), " ",
      h("a", { href: `mailto:${privacy.contact}` }, privacy.contact), ".");
  }
}).catch(() => { /* the static text is still correct */ });
