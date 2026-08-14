"""Generate short natural-language spending insights from expense records via the Claude API."""

import logging
import os

import anthropic
from dotenv import load_dotenv

logger = logging.getLogger(__name__)

MODEL = "claude-sonnet-4-6"
MAX_TOKENS = 200
FALLBACK_INSIGHT = "Insights are currently unavailable. Please try again later."


def generate_insight(expenses: list[dict]) -> str:
    """Summarise spending patterns across a list of expenses into three short bullet insights.

    Args:
        expenses: Expense records as dicts, each expected to carry
            "amount_base_minor" (int, base-currency minor units), "category" (str),
            and "status" (str).

    Returns:
        Three short bullet-point insights as a single string, or a safe fallback
        string if the Claude API call fails for any reason.
    """
    load_dotenv()

    summary_lines = [
        f"- amount_base_minor={expense.get('amount_base_minor')}, "
        f"category={expense.get('category')}, status={expense.get('status')}"
        for expense in expenses
    ]
    summary = "\n".join(summary_lines) if summary_lines else "(no expenses)"

    try:
        client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))
        response = client.messages.create(
            model=MODEL,
            max_tokens=MAX_TOKENS,
            messages=[
                {
                    "role": "user",
                    "content": (
                        "Here is a summary of expense records:\n\n"
                        f"{summary}\n\n"
                        "Give exactly three short bullet-point insights about this "
                        "spending. Keep each bullet to one sentence."
                    ),
                }
            ],
        )
    except anthropic.NotFoundError:
        logger.exception("Claude API model not found")
        return FALLBACK_INSIGHT
    except anthropic.RateLimitError:
        logger.exception("Claude API rate limit exceeded")
        return FALLBACK_INSIGHT
    except anthropic.APIConnectionError:
        logger.exception("Network error calling Claude API")
        return FALLBACK_INSIGHT
    except anthropic.APIStatusError:
        logger.exception("Claude API returned an error status")
        return FALLBACK_INSIGHT
    except Exception:
        logger.exception("Unexpected error generating insights")
        return FALLBACK_INSIGHT

    text_blocks = [block.text for block in response.content if block.type == "text"]
    if not text_blocks:
        logger.error("Claude API response contained no text content")
        return FALLBACK_INSIGHT

    return "\n".join(text_blocks)
