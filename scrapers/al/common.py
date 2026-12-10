import json

SESSION_SITE_IDS = {
    "2011rs": "1058",
    "2012rs": "1059",
    "2012fs": "1060",
    "2013rs": "1061",
    "2014rs": "1062",
    "2015os": "1063",
    "2015rs": "1064",
    "2015fs": "1066",
    "2015ss": "1067",
    "2016rs": "1065",
    "2016fs": "1068",
    "2017rs": "1069",
    "2018rs": "1070",
    "2019rs": "1071",
    "2019fs": "1072",
    "2020rs": "1073",
    "2021rs": "1074",
    "2022rs": "1075",
    "2021s1": "1076",
    "2022s1": "1077",
    "2023rs": "1078",
}


# OPEN-1538: Alabama's 12-10 run died on a bare `403` from the GraphQL POST, and the log held no
# body kind, header names or client name to tell a bot wall from a bad request. This logs those
# facts, never body text, cookies, tokens or any header value except the User-Agent.
REFUSED_STATUSES = (401, 403, 429)
CHALLENGE_MARKERS = (
    b"cf-chl",
    b"just a moment",
    b"captcha",
    b"access denied",
    b"request blocked",
)


def body_kind(content: bytes) -> str:
    """One of html, json, empty, other, plus `+challenge` for an HTML page with a bot-wall marker."""
    text = (content or b"").strip()
    if not text:
        return "empty"
    try:
        json.loads(text)
        return "json"
    except ValueError:
        pass
    lowered = text[:20000].lower()
    if lowered.startswith(b"<") or b"<html" in lowered:
        if any(marker in lowered for marker in CHALLENGE_MARKERS):
            return "html+challenge"
        return "html"
    return "other"


def log_refusal(scraper, error, sent_headers: dict, what: str) -> None:
    """Warn once about a refused POST (401, 403, 429 or 5xx); the caller re-raises.

    A failure while describing the refusal must never replace the original error."""
    try:
        _log_refusal(scraper, error, sent_headers, what)
    except Exception:  # noqa: BLE001
        pass


def _log_refusal(scraper, error, sent_headers: dict, what: str) -> None:
    response = getattr(error, "response", None)
    status = getattr(response, "status_code", None)
    if response is None or not (
        status in REFUSED_STATUSES or 500 <= (status or 0) < 600
    ):
        return
    request_headers = (
        getattr(getattr(response, "request", None), "headers", None) or sent_headers
    )
    user_agent = request_headers.get("User-Agent") or getattr(
        scraper, "user_agent", None
    )
    scraper.warning(
        f"ALISON refused {what}: HTTP {status} {getattr(response, 'reason', '')}, "
        f"content-type {response.headers.get('Content-Type')!r}, "
        f"body {body_kind(response.content)}, "
        f"response header names {sorted(response.headers)}, "
        f"request header names {sorted(request_headers)}, user-agent {user_agent!r}"
    )
