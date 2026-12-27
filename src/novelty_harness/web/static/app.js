"use strict";
const $ = id => document.getElementById(id);
let csrf = null;
const errors = {
  LOGIN_FAILED: "The workspace password was not recognised.",
  LOGIN_REQUIRED: "Please sign in to your workspace again.",
  BUSY_OR_THROTTLED: "An assessment is already running, or login attempts are temporarily limited. Please try again shortly.",
  INVALID_REQUEST: "Check your idea, assessment date and consent before continuing.",
  SERVICE_UNAVAILABLE: "The assessment service is not available yet. Your request has not been presented as a successful assessment.",
  REQUEST_TOO_LARGE: "This request is too large. Please shorten the idea description."
};
function message(text) { $("message").textContent = text; $("message").hidden = !text; }
async function api(path, method = "GET", data) {
  const headers = {"Content-Type": "application/json"};
  if (csrf) headers["X-CSRF-Token"] = csrf;
  const response = await fetch(path, {method, headers, credentials: "same-origin", body: data === undefined ? undefined : JSON.stringify(data)});
  const result = await response.json();
  if (!response.ok) throw new Error(errors[result.error] || "The request could not complete. Please try again or check the server status.");
  return result;
}
function openWorkspace() { $("login-panel").hidden = true; $("workspace").hidden = false; $("as-of").value = new Date().toISOString().slice(0,10); }
async function poll(jobId) {
  $("progress-panel").hidden = false;
  try {
    const job = await api("/api/jobs/" + encodeURIComponent(jobId));
    $("state").textContent = job.state;
    $("stage").textContent = job.stage;
    // ADR-105: a run that stopped at the freeze has no report yet; it is written separately.
    const frozen = job.state === "succeeded" && job.formats.includes("frozen");
    $("status-title").textContent = frozen ? "Findings frozen; report not written yet" : job.state === "succeeded" ? "Your report is ready" : "Assessment progress";
    if (frozen) {
      $("downloads").replaceChildren();
      $("downloads").hidden = true;
      $("progress-help").textContent = "This run stopped at the frozen findings. The report is written afterwards by the separate report step; nothing is offered here.";
    } else if (job.state === "succeeded") {
      $("downloads").replaceChildren();
      const labels = {
        "summary.md": "Short report (2 pages)",
        "evidence.md": "Evidence appendix",
        "md": "Full report · Markdown",
        "json": "JSON",
        "yaml": "YAML",
        "search-plan-review-failure.json": "Search plan review failure record",
      };
      for (const format of ["summary.md", "evidence.md", "md", "json", "yaml", "search-plan-review-failure.json"]) {
        if (!job.formats.includes(format)) continue;
        const link = document.createElement("a");
        link.href = "/api/jobs/" + encodeURIComponent(jobId) + "/report." + format;
        link.textContent = labels[format];
        $("downloads").append(link);
      }
      $("downloads").hidden = false;
      $("progress-help").textContent = "Read the report’s evidence limitations alongside its findings. Limited research cannot establish universal absence.";
    } else if (["failed", "interrupted"].includes(job.state)) {
      $("progress-help").textContent = "No completed assessment is claimed. Recorded progress is preserved on the server. Reference: " + (job.error_code || job.state);
    } else {
      setTimeout(() => poll(jobId), 3000);
      return;
    }
    $("run").disabled = false;
  } catch (e) { message(e.message); $("run").disabled = false; }
}
async function recoverAndPoll(jobId) {
  const proof = sessionStorage.getItem("novcheck-job-recovery");
  try {
    if (proof) await api("/api/jobs/" + encodeURIComponent(jobId) + "/recover", "POST", {recovery_token: proof});
    poll(jobId);
  } catch (e) { message(e.message); }
}
$("login-form").addEventListener("submit", async event => {
  event.preventDefault(); message("");
  try {
    const result = await api("/api/session", "POST", {password: $("password").value});
    $("password").value = ""; csrf = result.csrf; openWorkspace();
    const job = sessionStorage.getItem("novcheck-job"); if (job) recoverAndPoll(job);
  } catch (e) { message(e.message); }
});
$("idea-form").addEventListener("submit", async event => {
  event.preventDefault(); message(""); $("run").disabled = true; $("downloads").hidden = true;
  try {
    const job = await api("/api/jobs", "POST", {idea: $("idea").value, as_of: $("as-of").value, consent: $("consent").checked});
    sessionStorage.setItem("novcheck-job", job.job_id);
    sessionStorage.setItem("novcheck-job-recovery", job.recovery_token);
    poll(job.job_id);
  } catch (e) { message(e.message); $("run").disabled = false; }
});
(async () => { try { const session = await api("/api/session"); csrf = session.csrf; openWorkspace(); const job = sessionStorage.getItem("novcheck-job"); if (job) recoverAndPoll(job); } catch (_) { /* Login form remains visible. */ } })();
