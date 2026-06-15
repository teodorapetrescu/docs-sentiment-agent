import os
from calendar import monthrange
import requests
from requests.auth import HTTPBasicAuth

def _auth() -> HTTPBasicAuth:
    return HTTPBasicAuth(os.environ["JIRA_EMAIL"], os.environ["JIRA_API_TOKEN"])

def _base() -> str:
    return os.environ["JIRA_BASE_URL"].rstrip("/")


def _adf_to_text(node) -> str:
    """Recursively extract plain text from an Atlassian Document Format node."""
    if isinstance(node, str):
        return node
    if isinstance(node, dict):
        if node.get("type") == "text":
            return node.get("text", "")
        return " ".join(_adf_to_text(c) for c in node.get("content", []))
    if isinstance(node, list):
        return " ".join(_adf_to_text(c) for c in node)
    return ""


def _docs_jql_filter() -> str:
    # Override via JIRA_DOCS_JQL_FILTER in .env to match your instance's project keys/labels.
    # Example: "project in (TW, DOCS) OR labels = documentation"
    custom = os.environ.get("JIRA_DOCS_JQL_FILTER", "").strip()
    if custom:
        return custom
    return 'labels = "documentation" OR component = "docs" OR summary ~ "docs"'


def search_doc_tickets(year: int, month: int, next_page_token: str = None) -> dict:
    """Fetch docs-related Jira tickets with meaningful human activity in the given month."""
    last_day = monthrange(year, month)[1]
    start_date = f"{year}-{month:02d}-01"
    end_date = f"{year}-{month:02d}-{last_day:02d}"

    # Require at least one meaningful human signal: a new comment or a new ticket.
    # This excludes automated app-only updates (e.g. checklist bots, field sync tools).
    jql = (
        f'({_docs_jql_filter()}) '
        f'AND updated >= "{start_date}" AND updated <= "{end_date}" '
        f'AND (comment >= "{start_date}" OR created >= "{start_date}") '
        f'ORDER BY updated DESC'
    )

    payload = {
        "jql": jql,
        "maxResults": 50,
        "fields": ["summary", "description", "comment", "status", "priority", "labels"],
    }
    if next_page_token:
        payload["nextPageToken"] = next_page_token

    resp = requests.post(
        f"{_base()}/rest/api/3/search/jql",
        json=payload,
        auth=_auth(),
        headers={"Accept": "application/json", "Content-Type": "application/json"},
    )
    if not resp.ok:
        raise requests.HTTPError(
            f"{resp.status_code} {resp.reason}: {resp.text}", response=resp
        )
    data = resp.json()

    tickets = []
    for issue in data.get("issues", []):
        fields = issue["fields"]
        comments = [
            _adf_to_text(c.get("body", ""))[:300]
            for c in (fields.get("comment") or {}).get("comments", [])[-5:]
        ]
        key = issue["key"]
        tickets.append({
            "key": key,
            "url": f"{_base()}/browse/{key}",
            "summary": fields.get("summary", ""),
            "description": _adf_to_text(fields.get("description") or "")[:400],
            "status": fields.get("status", {}).get("name", ""),
            "comments": comments,
        })

    return {
        "tickets": tickets,
        "total": data.get("total", 0),
        "returned": len(tickets),
        "next_page_token": data.get("nextPageToken"),
    }
