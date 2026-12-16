(function () {
  "use strict";
  const labels = {
    queued: "Waiting",
    running: "Processing",
    completed: "Complete",
    partial: "Finished with limits",
    failed: "Error",
    blocked: "Needs input",
    awaiting_merge: "Needs review",
    merging: "Applying update",
    duplicate: "Already processed",
    discarded: "Discarded",
    interrupted: "Interrupted",
  };
  function description(job) {
    if (job.status === "partial") {
      if (job.operation === "health") return "Scan finished. Some pages were not reviewed; see the unread-pages list.";
      const warning = job.events.find(event => event.message.startsWith("Extraction warning:"));
      return "Processing finished; available content was used to create drafts. Coverage is limited: " + (warning ?
        warning.message.slice("Extraction warning:".length).trim() :
        "open the report for extraction gaps. This is not a running or stuck job.");
    }
    if (job.status === "blocked") return "The document could not be read. Upload a readable version; see the report for what is needed.";
    if (job.status === "failed") return job.error ?
      "Processing stopped. Read the error below before retrying." :
      "Processing stopped. Open Report and activity for the error details.";
    if (job.status === "awaiting_merge") return "Review the proposed changes, then merge or discard. The live wiki has not changed.";
    return "";
  }
  window.WikiJobStatus = Object.freeze({
    label: status => labels[status] || "Unknown status",
    description,
  });
})();
