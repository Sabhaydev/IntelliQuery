"""Optional AI drafting with Claude. Never required, and never trusted on its own.

Whatever comes back is only a draft: it goes through the same parser, schema check and
execution policy as anything else, and the user has to accept it.
"""
import logging
from functools import lru_cache

import anthropic
from pydantic import BaseModel, ValidationError

from .config import get_settings
from .schema_meta import Schema

log = logging.getLogger(__name__)


class Draft(BaseModel):
    sql: str | None
    explanation: str
    assumptions: list[str]
    clarifying_question: str | None


class AIUnavailable(RuntimeError):
    """The message is safe to show to the user."""


SYSTEM = """You draft PostgreSQL SELECT queries for beginners who are learning SQL.

Use only the tables and columns in the schema you are given. Write one SELECT statement, \
with one clause per line and short table aliases when tables are joined. Never write \
statements that change data.

If the request needs something the schema does not have, or could reasonably mean two \
different things, leave sql empty and ask one short, specific question instead of guessing.

Keep the explanation to two or three plain sentences, and list any assumption you made."""


@lru_cache
def _client() -> anthropic.Anthropic:
    # Credentials come from the environment or an `ant auth login` profile.
    return anthropic.Anthropic(timeout=get_settings().ai_timeout_seconds, max_retries=1)


def describe(schema: Schema) -> str:
    """Names and types only. No rows from the database are ever sent."""
    lines = []
    for t in schema.tables.values():
        cols = ", ".join(
            f"{c.name} {c.type}" + (f" references {c.references.table}({c.references.column})" if c.references else "")
            for c in t.columns)
        lines.append(f"{t.name}({cols})")
    return "\n".join(lines)


def draft(goal: str, schema: Schema) -> Draft:
    try:
        response = _client().beta.messages.parse(
            model=get_settings().ai_model,
            max_tokens=16000,
            system=SYSTEM,
            output_config={"effort": "medium"},
            output_format=Draft,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=[{"role": "user", "content": f"Schema:\n{describe(schema)}\n\nRequest: {goal}"}],
        )
    except (ValidationError, ValueError) as e:
        raise AIUnavailable("The AI reply could not be read. Please try again.") from e
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as e:
        raise AIUnavailable("AI drafting is switched on, but its credentials were not accepted.") from e
    except anthropic.RateLimitError as e:
        raise AIUnavailable("The AI service is busy. Please try again in a minute.") from e
    except anthropic.APIStatusError as e:
        log.warning("AI request failed with status %s", e.status_code)
        raise AIUnavailable("The AI service could not answer this time.") from e
    except anthropic.APIConnectionError as e:
        raise AIUnavailable("The AI service could not be reached. Check the internet connection.") from e
    except anthropic.AnthropicError as e:  # for example, no credentials configured
        raise AIUnavailable("AI drafting is switched on, but no credentials are set up.") from e
    if response.stop_reason != "end_turn" or response.parsed_output is None:
        raise AIUnavailable("The AI service did not return a usable draft.")
    return response.parsed_output
