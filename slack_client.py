import os
import re
from calendar import monthrange
from datetime import date, timedelta
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

_bot_client = None
_user_client = None

def _get_bot_client() -> WebClient:
    global _bot_client
    if _bot_client is None:
        _bot_client = WebClient(token=os.environ["SLACK_BOT_TOKEN"])
    return _bot_client

def _get_user_client() -> WebClient | None:
    global _user_client
    token = os.environ.get("SLACK_USER_TOKEN", "").strip()
    if not token:
        return None
    if _user_client is None:
        _user_client = WebClient(token=token)
    return _user_client


def notify_channel(channel_id: str, message: str) -> None:
    _get_bot_client().chat_postMessage(channel=channel_id, text=message)


# Slack's search.messages API does not support parenthesized OR grouping —
# a query like "(documentation OR docs)" silently matches nothing. Search one
# term at a time and merge the results instead.
SEARCH_TERMS = ["documentation", "docs", '"user guide"', '"release notes"']


# Valid Slack channel names: lowercase letters, digits, hyphen, underscore, period.
# Slack Connect conversations report the external org's display name instead
# (e.g. "Voya Services Company") and DMs report a user ID — neither matches.
_CHANNEL_NAME_RE = re.compile(r"^[a-z0-9._-]+$")


def _is_public_internal(channel: dict) -> bool:
    """True only for public, internal channels — the user-token search also
    returns DMs, private channels, and Slack Connect channels shared with
    external orgs, none of which belong in a published report. Note that
    is_ext_shared is unreliable here (false even for Connect channels), so
    the channel-name check is what actually catches them."""
    return (
        channel.get("is_channel", False)
        and not channel.get("is_private", False)
        and not channel.get("is_im", False)
        and not channel.get("is_mpim", False)
        and not channel.get("is_ext_shared", False)
        and not channel.get("is_pending_ext_shared", False)
        and bool(_CHANNEL_NAME_RE.match(channel.get("name", "")))
    )


def _fetch_and_merge(client: WebClient, query: str, page: int, sort: str, sort_dir: str, merged: dict) -> dict:
    """Fetch one page of search results and merge public-internal matches
    into `merged`, deduped by (channel, ts) — a message matching both "docs"
    and "documentation", or both the relevance and date samples, should only
    appear once. Returns the raw messages payload for total/pagination info."""
    result = client.search_messages(
        query=query,
        count=50,
        page=page,
        sort=sort,
        sort_dir=sort_dir,
    )
    msgs = result["messages"]
    for m in msgs["matches"]:
        if not _is_public_internal(m["channel"]):
            continue
        key = (m["channel"]["name"], m["ts"])
        if key not in merged:
            merged[key] = {
                "text": m["text"][:500],
                "channel": m["channel"]["name"],
                "timestamp": m["ts"],
            }
    return msgs


def search_doc_messages(year: int, month: int, page: int = 1) -> dict:
    """Search all public Slack channels for doc-related messages in the given month."""
    last_day = monthrange(year, month)[1]
    # Slack after/before are exclusive, so subtract/add one day to cover the full month.
    after = (date(year, month, 1) - timedelta(days=1)).isoformat()
    before = (date(year, month, last_day) + timedelta(days=1)).isoformat()

    client = _get_user_client()
    if client is None:
        print("  ! SLACK_USER_TOKEN not set — skipping Slack search.")
        return {"messages": [], "total": 0, "page": page, "total_pages": 1}

    merged: dict[tuple, dict] = {}
    total = 0
    total_pages = 1
    last_error = None

    for term in SEARCH_TERMS:
        query = f"{term} after:{after} before:{before}"

        # Each requested page blends two samples per term:
        # 1. the Nth page of relevance-ranked results (best matches from the
        #    whole month), and
        # 2. one date-sorted page taken from a different part of the month on
        #    each call, so repeated calls walk across the full date range
        #    instead of clustering at the start of the month.
        try:
            msgs = _fetch_and_merge(client, query, page, "score", "desc", merged)
        except SlackApiError as e:
            last_error = e.response["error"]
            print(f"  ! Slack search error for {term} (page {page}): {last_error}")
            continue

        total += msgs["total"]
        page_count = max(1, msgs.get("pagination", {}).get("page_count", 1))
        total_pages = max(total_pages, page_count)

        stride = max(1, page_count // 4)
        spread_page = (page - 1) * stride % page_count + 1
        try:
            _fetch_and_merge(client, query, spread_page, "timestamp", "asc", merged)
        except SlackApiError as e:
            last_error = e.response["error"]
            print(f"  ! Slack search error for {term} (spread page {spread_page}): {last_error}")

    if last_error and not merged:
        return {"error": last_error, "messages": [], "total": 0, "page": 1, "total_pages": 1}

    return {
        "messages": list(merged.values()),
        "total": total,
        "page": page,
        "total_pages": total_pages,
    }
