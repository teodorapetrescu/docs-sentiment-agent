import json
import anthropic
from slack_client import search_doc_messages
from jira_client import search_doc_tickets

TOOLS = [
    {
        "name": "search_slack_for_docs",
        "description": (
            "Search all public Slack channels for messages about documentation "
            "in the target month. Each page blends the most relevant matches "
            "with a sample drawn from a different part of the month, so "
            "requesting consecutive pages covers the full date range."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "year":  {"type": "integer", "description": "4-digit year"},
                "month": {"type": "integer", "description": "Month number 1–12"},
                "page":  {"type": "integer", "description": "Page number, starting at 1", "default": 1},
            },
            "required": ["year", "month"],
        },
    },
    {
        "name": "search_jira_for_doc_tickets",
        "description": (
            "Fetch Jira tickets related to documentation that were created or "
            "updated in the target month. Returns up to 50 tickets per call. "
            "Pass next_page_token from the previous response to paginate."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "year":            {"type": "integer"},
                "month":           {"type": "integer"},
                "next_page_token": {"type": "string", "description": "Pagination cursor from previous response"},
            },
            "required": ["year", "month"],
        },
    },
]

SYSTEM_PROMPT = """You are a documentation sentiment analyst. Your job is to analyze user
feedback about documentation quality gathered from Slack and Jira, then produce a
structured JSON report.

Workflow:
1. Call search_slack_for_docs and search_jira_for_doc_tickets to collect data.
   Paginate until you have gathered a representative sample (at minimum 10 pages of Slack
   results and 2 pages of Jira tickets, or until exhausted). Slack pages blend
   relevance-ranked matches with date-spread samples, so each additional page improves
   both quality and coverage of the month. For Jira, pass the next_page_token returned
   by each response to fetch the next page.
2. Classify each item's sentiment toward documentation as positive, negative, neutral,
   or mixed. Focus on: clarity, completeness, accuracy, discoverability, examples.
3. Group items by product area or documentation section where possible.
4. Return ONLY a valid JSON object — no prose before or after — matching this schema:

{
  "period": "<Month YYYY>",
  "total_analyzed": <integer>,
  "overall_sentiment": "<positive|negative|neutral|mixed>",
  "areas": [
    {
      "name": "<area name>",
      "sentiment": "<positive|negative|neutral|mixed>",
      "positive": <integer>,
      "negative": <integer>,
      "neutral": <integer>,
      "top_issues": ["<issue>"],
      "top_praise": ["<praise>"],
      "quotes": ["<verbatim quote>"],
      "ticket_refs": [{"key": "<e.g. DOC-123>", "url": "<full Jira URL>", "summary": "<ticket summary>"}]
    }
  ],
  "top_themes": ["<theme>"],
  "recommendations": ["<actionable recommendation>"],
  "summary": "<2–3 sentence executive summary>"
}"""


def _dispatch(tool_name: str, tool_input: dict) -> str:
    if tool_name == "search_slack_for_docs":
        result = search_doc_messages(
            year=tool_input["year"],
            month=tool_input["month"],
            page=tool_input.get("page", 1),
        )
    elif tool_name == "search_jira_for_doc_tickets":
        result = search_doc_tickets(
            year=tool_input["year"],
            month=tool_input["month"],
            next_page_token=tool_input.get("next_page_token"),
        )
    else:
        result = {"error": f"Unknown tool: {tool_name}"}
    return json.dumps(result)


def run_sentiment_analysis(year: int, month: int) -> dict:
    client = anthropic.Anthropic()
    messages = [
        {
            "role": "user",
            "content": (
                f"Analyse documentation sentiment for {year}-{month:02d}. "
                f"Gather data from Slack and Jira, then return the JSON report."
            ),
        }
    ]

    while True:
        response = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=8192,
            temperature=0,
            # Auto-cache the conversation so far — each loop iteration re-sends
            # the full history (thousands of Slack messages), and caching makes
            # those repeated reads ~90% cheaper.
            cache_control={"type": "ephemeral"},
            system=[
                {
                    "type": "text",
                    "text": SYSTEM_PROMPT,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            tools=TOOLS,
            messages=messages,
        )

        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason == "end_turn":
            full_text = " ".join(
                block.text for block in response.content if block.type == "text"
            ).strip()
            if not full_text:
                raise ValueError("Agent returned no text content.")
            if full_text.startswith("```"):
                full_text = full_text.split("\n", 1)[1].rsplit("```", 1)[0].strip()
            start = full_text.find("{")
            end = full_text.rfind("}") + 1
            if start == -1 or end == 0:
                raise ValueError(f"No JSON found in response: {full_text[:300]}")
            return json.loads(full_text[start:end])

        if response.stop_reason == "tool_use":
            tool_results = []
            for block in response.content:
                if block.type == "tool_use":
                    print(f"  → calling {block.name}({block.input})")
                    result_content = _dispatch(block.name, block.input)
                    tool_results.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "content": result_content,
                        }
                    )
            messages.append({"role": "user", "content": tool_results})
            continue

        if response.stop_reason == "max_tokens":
            # Context is full — ask Claude to wrap up with what it has gathered so far.
            messages.append({
                "role": "user",
                "content": (
                    "You have reached the output limit. Based on the data you have gathered "
                    "so far, produce the final JSON report now. Do not call any more tools."
                ),
            })
            continue

        raise ValueError(f"Unexpected stop_reason: {response.stop_reason}")
