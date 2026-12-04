# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""GitHub Actions: workflow runs, jobs and steps, logs, re-run, cancel, run a workflow. No NVDA or wx imports."""

from urllib.parse import quote

from .githubApi import ApiError, downloadPlain

STATUSES = ("", "queued", "in_progress", "completed", "success", "failure", "cancelled", "skipped",
            "action_required", "waiting")
MAX_LOG_BYTES = 3_000_000


def _repo(owner, repo):
    return f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}"


def listRuns(api, owner, repo, branch="", status="", workflowId=None, limit=100):
    params = {}
    if branch:
        params["branch"] = branch
    if status:
        params["status"] = status
    path = f"{_repo(owner, repo)}/actions/runs"
    if workflowId:
        path = f"{_repo(owner, repo)}/actions/workflows/{int(workflowId)}/runs"
    return api.getPages(path, "workflow_runs", params=params, limit=limit)


def listWorkflows(api, owner, repo):
    return api.getPages(f"{_repo(owner, repo)}/actions/workflows", "workflows", limit=100)


def runJobs(api, owner, repo, runId):
    return api.getPages(f"{_repo(owner, repo)}/actions/runs/{int(runId)}/jobs", "jobs", limit=200)


def resultText(item):
    """Plain words for a run, job or step result."""
    status = item.get("status", "")
    if status != "completed":
        return status.replace("_", " ") or "unknown"
    return (item.get("conclusion") or "completed").replace("_", " ")


def runSummary(run, jobs):
    """Every job and step with its result, as readable text."""
    lines = [f"{run.get('name') or run.get('display_title', '')}: {resultText(run)}",
             f"Run {run.get('run_number', '')}, event {run.get('event', '')}, branch {run.get('head_branch', '')}",
             f"Commit: {(run.get('head_sha') or '')[:7]} {(run.get('display_title') or '')}",
             f"Started: {(run.get('run_started_at') or run.get('created_at') or '').replace('T', ' ')[:16]}",
             ""]
    for job in jobs:
        lines.append(f"Job {job.get('name', '')}: {resultText(job)}")
        for step in job.get("steps") or []:
            lines.append(f"  Step {step.get('number', '')} {step.get('name', '')}: {resultText(step)}")
        lines.append("")
    return "\n".join(lines).rstrip()


def jobLog(api, owner, repo, jobId):
    """The log text of one job. GitHub sends it from a separate download address, fetched without the token."""
    url = api.redirectTarget(f"{_repo(owner, repo)}/actions/jobs/{int(jobId)}/logs")
    raw = downloadPlain(url, maxBytes=MAX_LOG_BYTES + 1)
    text = raw.decode("utf-8", errors="replace")
    if len(raw) > MAX_LOG_BYTES:
        text = text[:MAX_LOG_BYTES] + "\n\n[Log truncated.]"
    return text


def rerun(api, owner, repo, runId, failedOnly=False):
    suffix = "rerun-failed-jobs" if failedOnly else "rerun"
    api.request("POST", f"{_repo(owner, repo)}/actions/runs/{int(runId)}/{suffix}")


def cancel(api, owner, repo, runId):
    api.request("POST", f"{_repo(owner, repo)}/actions/runs/{int(runId)}/cancel")


def dispatch(api, owner, repo, workflowId, ref):
    """Start a workflow that has the workflow_dispatch trigger."""
    if not ref.strip():
        raise ApiError("Choose a branch first.")
    api.request("POST", f"{_repo(owner, repo)}/actions/workflows/{int(workflowId)}/dispatches",
                body={"ref": ref.strip()})
