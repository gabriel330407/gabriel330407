"""Optional Claude features. The core product works without them.

Install with `pip install "conformkit[ai]"`, then sign in with `ant auth login`
or set ANTHROPIC_API_KEY. Only structured findings are sent to the model
(scores, finding titles, fixes and legal references), never raw page HTML
or contact details.

Requests opt into server-side fallbacks (`fallbacks="default"` with the
`server-side-fallback-2026-07-01` beta): if the model declines a request, the
API re-runs it on Anthropic's recommended fallback model in the same call,
billed at that model's rates. The response records whether that happened.
"""

from __future__ import annotations

import json
import re

MODEL = "claude-opus-5-5"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_TOKENS = 16000


class AIError(RuntimeError):
    pass


class AIUnavailable(AIError):
    pass


class AIRefused(AIError):
    pass


MEMO_SYSTEM = (
    "You help small connected-product manufacturers act on an automated check of their public "
    "security-disclosure pages. Write for a founder or engineering lead who is not a lawyer. "
    "Use only the findings provided: do not invent facts about the company, and do not state that the company "
    "is or is not compliant, because the check sees public web pages only. Cite the legal references exactly as "
    "given. Output Markdown with three sections: 'Fix first' (the three most important gaps, each with why it "
    "matters and the concrete fix), 'Next 30 days' (a short ordered plan), and 'Questions for your counsel'. "
    "Stay under 450 words."
)

TRIAGE_SYSTEM = (
    "You help a product security team triage a known-exploited vulnerability found in a component listed in "
    "their SBOM, so they can decide whether EU Cyber Resilience Act Article 14 reporting applies. You do not "
    "decide for them. Using only the alert and product context provided, write Markdown with: 'What to verify' "
    "(the specific facts that decide whether the product is affected: vulnerable code present, reachable, "
    "attacker-controllable, mitigations), 'If affected' (the Article 14 steps and clocks: 24-hour early warning, "
    "72-hour notification, final report within 14 days of a corrective measure, user information), and "
    "'If not affected' (the VEX justification to record). Do not include exploit code or attack instructions. "
    "Stay under 400 words."
)


def _client(client=None):
    if client is not None:
        return client
    try:
        import anthropic
    except ImportError as exc:
        raise AIUnavailable('AI features need the Anthropic SDK: pip install "conformkit[ai]"') from exc
    return anthropic.Anthropic()


def _ask(system: str, payload: dict, client=None, effort: str = "medium") -> dict:
    api = _client(client)
    try:
        import anthropic
        api_errors = (anthropic.APIError,)
    except ImportError:  # a test double was injected
        anthropic = None
        api_errors = ()
    try:
        response = api.beta.messages.create(
            model=MODEL,
            max_tokens=MAX_TOKENS,
            betas=[FALLBACK_BETA],
            fallbacks="default",
            output_config={"effort": effort},
            system=system,
            messages=[{"role": "user", "content": json.dumps(payload, indent=2, sort_keys=True)}],
        )
    except api_errors as exc:  # type: ignore[misc]
        raise AIError(_describe_error(exc, anthropic)) from exc

    if response.stop_reason == "refusal":
        details = getattr(response, "stop_details", None)
        category = getattr(details, "category", None) if details else None
        raise AIRefused(f"the model declined this request (category: {category or 'unspecified'}), "
                        "including the fallback model")
    text = "".join(block.text for block in response.content if getattr(block, "type", "") == "text")
    iterations = getattr(getattr(response, "usage", None), "iterations", None) or []
    fallback_used = any(getattr(entry, "type", "") == "fallback_message" for entry in iterations)
    return {
        "text": text.strip(),
        "model": getattr(response, "model", MODEL),
        "fallback_used": fallback_used,
        "truncated": response.stop_reason == "max_tokens",
        "request_id": getattr(response, "_request_id", None),
    }


def _describe_error(exc, anthropic) -> str:
    if anthropic is None:
        return str(exc)
    if isinstance(exc, anthropic.AuthenticationError):
        return "Anthropic authentication failed: run `ant auth login` or set ANTHROPIC_API_KEY"
    if isinstance(exc, anthropic.PermissionDeniedError):
        return "the API key lacks permission for this model"
    if isinstance(exc, anthropic.RateLimitError):
        return "rate limited by the Anthropic API after retries; try again later"
    if isinstance(exc, anthropic.BadRequestError):
        return f"bad request: {getattr(exc, 'message', exc)}"
    if isinstance(exc, anthropic.APIStatusError):
        return f"Anthropic API error {exc.status_code}: {getattr(exc, 'message', exc)}"
    if isinstance(exc, anthropic.APIConnectionError):
        return "could not reach the Anthropic API (network)"
    return str(exc)


RE_EMAIL = re.compile(r"(mailto:)?[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I)


def _redact(value):
    if isinstance(value, str):
        return RE_EMAIL.sub("[email]", value)[:400]
    if isinstance(value, list):
        return [_redact(v) for v in value]
    return value


def findings_payload(scan: dict, classification: dict | None = None) -> dict:
    """The only scan data sent to the model: no evidence snippets, email addresses redacted."""
    payload = {
        "domain": scan.get("domain"),
        "score": scan.get("score"),
        "grade": scan.get("grade"),
        "findings": [
            {k: _redact(f.get(k)) for k in ("id", "status", "title", "detail", "fix", "legal")}
            for f in scan.get("findings", []) if f.get("max_points")
        ],
    }
    if classification:
        payload["product"] = {
            "name": classification.get("product"),
            "eu_cra_class": (classification.get("eu_cra") or {}).get("cra_class"),
            "uk_psti_in_scope": (classification.get("uk_psti") or {}).get("in_scope"),
            "au_in_scope": (classification.get("au_smart_devices") or {}).get("in_scope"),
        }
    return payload


def remediation_memo(scan: dict, classification: dict | None = None, client=None) -> dict:
    if scan.get("conclusive") is False:
        raise AIError("this scan could not read the site, so there are no findings to explain; scan again first")
    return _ask(MEMO_SYSTEM, findings_payload(scan, classification), client=client)


def triage_notes(alert: dict, product_context: dict, client=None) -> dict:
    payload = {
        "alert": {k: alert.get(k) for k in ("component", "version", "vuln_id", "aliases", "summary", "severity",
                                             "exploited_sources", "fixed_versions")},
        "product": {k: product_context.get(k) for k in ("name", "versions", "description", "how_component_is_used")},
    }
    return _ask(TRIAGE_SYSTEM, payload, client=client)
