import os
import sys
from calendar import monthrange
from datetime import date
from dotenv import load_dotenv

load_dotenv()

from agent import run_sentiment_analysis
from confluence_client import create_sentiment_page
from slack_client import notify_channel


def is_last_day_of_month() -> bool:
    today = date.today()
    return today.day == monthrange(today.year, today.month)[1]


def parse_month_arg() -> tuple[int, int] | None:
    """Return (year, month) from a --month YYYY-MM argument, or None."""
    if "--month" not in sys.argv:
        return None
    try:
        value = sys.argv[sys.argv.index("--month") + 1]
        year, month = value.split("-")
        return int(year), int(month)
    except (IndexError, ValueError):
        print("Invalid --month value. Use the format --month YYYY-MM, e.g. --month 2026-05.")
        sys.exit(1)


def main() -> None:
    today = date.today()
    explicit_month = parse_month_arg()

    if explicit_month is None and "--force" not in sys.argv and not is_last_day_of_month():
        print(f"Today is {today} — not the last day of the month. Exiting.")
        print("Run with --force to override, or --month YYYY-MM to analyze a specific month.")
        sys.exit(0)

    year, month = explicit_month if explicit_month else (today.year, today.month)
    month_label = date(year, month, 1).strftime("%B %Y")
    print(f"Starting docs sentiment analysis for {month_label}…")

    report = run_sentiment_analysis(year, month)

    page_title = f"Docs Sentiment Report — {month_label}"
    page_url = create_sentiment_page(page_title, report)

    try:
        notify_channel(
            os.environ["SLACK_NOTIFY_CHANNEL_ID"],
            f"Docs Sentiment Report for {month_label} is ready: {page_url}",
        )
    except Exception as e:
        print(f"Slack notification skipped: {e}")

    print("Done.")


if __name__ == "__main__":
    main()
