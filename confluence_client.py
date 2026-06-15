import os
import requests
from requests.auth import HTTPBasicAuth


def _auth() -> HTTPBasicAuth:
    return HTTPBasicAuth(os.environ["JIRA_EMAIL"], os.environ["JIRA_API_TOKEN"])

def _base() -> str:
    return os.environ["CONFLUENCE_BASE_URL"].rstrip("/")


def _report_to_storage(report: dict) -> str:
    """Convert the JSON sentiment report to Confluence storage format (XHTML)."""
    overall = report.get("overall_sentiment", "—").capitalize()
    total = report.get("total_analyzed", 0)
    summary = report.get("summary", "")
    areas = report.get("areas", [])
    themes = report.get("top_themes", [])
    recommendations = report.get("recommendations", [])

    def sentiment_label(s: str) -> str:
        return {"positive": "Positive", "negative": "Negative",
                "neutral": "Neutral", "mixed": "Mixed"}.get(s, s.capitalize())

    areas_rows = ""
    for a in areas:
        pos = a.get("positive", 0)
        neg = a.get("negative", 0)
        neu = a.get("neutral", 0)
        issues = "; ".join(a.get("top_issues", []))
        ticket_links = " ".join(
            f'<a href="{t["url"]}">{t["key"]}</a>'
            for t in a.get("ticket_refs", [])
        )
        areas_rows += (
            f"<tr>"
            f"<td>{a.get('name', '')}</td>"
            f"<td>{sentiment_label(a.get('sentiment', ''))}</td>"
            f"<td>+{pos} / -{neg} / ~{neu}</td>"
            f"<td>{issues}</td>"
            f"<td>{ticket_links if ticket_links else '—'}</td>"
            f"</tr>"
        )

    themes_li = "".join(f"<li>{t}</li>" for t in themes)
    recs_li = "".join(f"<li>{r}</li>" for r in recommendations)

    quotes_html = ""
    for a in areas:
        for q in a.get("quotes", [])[:2]:
            quotes_html += f'<blockquote><p>{q}</p><p><em>— {a.get("name", "")}</em></p></blockquote>'

    return f"""
<h2>Overview</h2>
<p><strong>Period:</strong> {report.get("period", "")}</p>
<p><strong>Items analysed:</strong> {total}</p>
<p><strong>Overall sentiment:</strong> {sentiment_label(overall)}</p>
<p>{summary}</p>

<h2>Sentiment by Area</h2>
<table>
  <tbody>
    <tr>
      <th>Area</th>
      <th>Sentiment</th>
      <th>+&nbsp;/&nbsp;−&nbsp;/&nbsp;~</th>
      <th>Top Issues</th>
      <th>Jira Tickets</th>
    </tr>
    {areas_rows}
  </tbody>
</table>

<h2>Top Themes</h2>
<ul>{themes_li}</ul>

<h2>Recommendations</h2>
<ul>{recs_li}</ul>

<h2>Representative Quotes</h2>
{quotes_html if quotes_html else "<p>No quotes collected.</p>"}
""".strip()


def create_sentiment_page(title: str, report: dict) -> str:
    """Create a Confluence page and return the new page ID."""
    space_key = os.environ["CONFLUENCE_SPACE_KEY"]
    parent_id = os.environ["CONFLUENCE_PARENT_PAGE_ID"]
    body = _report_to_storage(report)

    payload = {
        "type": "page",
        "title": title,
        "space": {"key": space_key},
        "ancestors": [{"id": parent_id}],
        "body": {
            "storage": {
                "value": body,
                "representation": "storage",
            }
        },
    }

    headers = {"Accept": "application/json", "Content-Type": "application/json"}

    candidate = title
    counter = 0
    while True:
        payload["title"] = candidate
        resp = requests.post(
            f"{_base()}/rest/api/content",
            json=payload,
            auth=_auth(),
            headers=headers,
        )
        if resp.ok:
            break
        if resp.status_code == 400 and "title" in resp.text.lower():
            counter += 1
            candidate = f"{title} ({counter})"
            continue
        raise requests.HTTPError(
            f"{resp.status_code} {resp.reason}: {resp.text}", response=resp
        )

    page_id = resp.json()["id"]
    page_url = f"{_base()}/spaces/{os.environ['CONFLUENCE_SPACE_KEY']}/pages/{page_id}"
    print(f"Confluence page created/updated: {page_url}")
    return page_url
