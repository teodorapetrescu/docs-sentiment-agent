# Workplace Sentiment Agent

An AI agent that reads your company's Slack and Jira activity each month and produces a structured sentiment report — broken down by area, theme, and actionable recommendation. Point it at any topic (documentation quality, onboarding friction, tooling pain points, cross-team communication) and get a leadership-ready summary in minutes.

Built with Anthropic's Claude and an agentic tool-use loop. Runs locally or on a monthly GitHub Actions schedule. No infrastructure required beyond credentials.

---

## Origin

This agent started as a docs-specific tool: a technical writing team needed a way to track what users were saying about their documentation across hundreds of Slack channels and Jira tickets every month. The manual process took hours; the agent takes about 3 minutes.

Once it was running, it became clear the same pattern works for any department — customer success, platform engineering, security, product — wherever feedback lives in Slack and Jira. The search terms are the only thing that changes.

---

## What it produces

For each month, the agent publishes a Confluence page with:

| Section | What's inside |
|---|---|
| **Overview** | Overall sentiment, total items analyzed, 2–3 sentence executive summary |
| **Sentiment by Area** | Breakdown per product or team: positive/negative/neutral counts, top issues, Jira ticket links |
| **Top Themes** | Cross-cutting patterns that appear across multiple areas |
| **Recommendations** | Specific, actionable next steps |
| **Representative Quotes** | Verbatim Slack and Jira excerpts that support the findings |

---

## How the agentic loop works

The agent doesn't run a fixed pipeline — it decides how much data to gather before synthesizing.

```
run_agent.py
    │
    └── agent.py: run_sentiment_analysis(year, month)
            │
            ├── [loop] Claude calls search_slack_for_docs(year, month, page)
            │       → slack_client.py: search 4 terms × 2 sort strategies, merge + dedup
            │
            ├── [loop] Claude calls search_jira_for_doc_tickets(year, month, next_page_token)
            │       → jira_client.py: JQL filter, paginate 50 tickets/page
            │
            └── [stop_reason: end_turn] Claude returns structured JSON report
                    │
                    ├── confluence_client.py: POST /rest/api/content → Confluence page
                    └── slack_client.py: notify_channel() → Slack message with page URL
```

Claude drives the loop. It paginates through Slack and Jira until it has a representative sample, then synthesizes everything into JSON matching the report schema. The code never hardcodes how many pages to fetch — Claude decides based on what it finds.

**Prompt caching** (`cache_control: ephemeral`) is applied to both the system prompt and the full conversation history. Each loop iteration re-sends thousands of tokens of Slack messages; caching makes those repeated reads ~90% cheaper.

---

## Tech stack

| Component | Technology |
|---|---|
| AI backbone | Anthropic Claude (`claude-sonnet-4-6`) via `anthropic` SDK |
| Slack data | `slack-sdk` — `search.messages` (user token) + `chat.postMessage` (bot token) |
| Jira data | Jira REST API v3 (`/rest/api/3/search/jql`) |
| Report output | Confluence REST API (`/rest/api/content`) — Confluence storage format (XHTML) |
| Scheduling | GitHub Actions cron (`0 8 28-31 * *`) |

---

## Setup

### Prerequisites

- Anthropic API key
- Slack workspace with:
  - A **bot token** (`xoxb-`) with `chat:write` scope — for sending the notification
  - A **user token** (`xoxp-`) with `search:read` scope — for searching messages
- Jira Cloud account with an API token
- Confluence Cloud account (same Atlassian credentials as Jira)

### 1. Clone and install

```bash
git clone https://github.com/teodorapetrescu/docs-sentiment-agent.git
cd docs-sentiment-agent
pip install -r requirements.txt
```

### 2. Configure credentials

```bash
cp .env.example .env
# Fill in all values in .env
```

| Variable | Description |
|---|---|
| `ANTHROPIC_API_KEY` | Your Anthropic API key |
| `SLACK_BOT_TOKEN` | Bot token for sending the notification message |
| `SLACK_USER_TOKEN` | User token for searching Slack messages (optional — skips Slack search if absent) |
| `SLACK_NOTIFY_CHANNEL_ID` | Channel ID where the agent posts the report link |
| `JIRA_BASE_URL` | Your Atlassian base URL, e.g. `https://your-org.atlassian.net` |
| `JIRA_EMAIL` | Email for Jira/Confluence API auth |
| `JIRA_API_TOKEN` | Atlassian API token |
| `CONFLUENCE_BASE_URL` | Your Confluence base URL |
| `CONFLUENCE_SPACE_KEY` | Space where reports are created, e.g. `DOCS` |
| `CONFLUENCE_PARENT_PAGE_ID` | ID of the parent page for monthly report pages |

**Optional:** Set `JIRA_DOCS_JQL_FILTER` to customize which Jira tickets the agent analyzes. Default: `labels = "documentation" OR component = "docs" OR summary ~ "docs"`. Change this to match your team's project keys or labels.

### 3. Run locally

Analyze a specific month:

```bash
python run_agent.py --month 2026-05
```

Run for the current month (normally auto-triggers on the last day):

```bash
python run_agent.py --force
```

### 4. Schedule with GitHub Actions

Add all `.env` values as repository secrets, then push the repo. The included workflow (`.github/workflows/monthly_sentiment.yml`) runs automatically on the last day of each month at 08:00 UTC.

Trigger a manual run any time from **Actions → Monthly Sentiment Report → Run workflow**.

---

## Adapting to your use case

The search terms in `slack_client.py` are the primary lever:

```python
SEARCH_TERMS = ["documentation", "docs", '"user guide"', '"release notes"']
```

Replace these with terms relevant to your focus area — `"onboarding"`, `"deploy"`, `"incident"`, `"API"` — and update the Jira filter to match. The agent's analysis prompt in `agent.py` is general-purpose and works without changes.

---

## Cost note

A typical month processes ~500–1,500 Slack messages and 50–150 Jira tickets. With prompt caching enabled, a full run costs approximately $0.30–$0.80 in Anthropic API credits. Without caching, the same run would cost 5–10× more due to the large conversation history being re-sent on each tool-use loop iteration.
