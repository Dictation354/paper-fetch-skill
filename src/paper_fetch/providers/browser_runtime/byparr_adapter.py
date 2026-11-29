"""Recognize the interstitials handled by the pinned Byparr adapter."""


def supported_challenge(*, title="", html="", headers=None) -> bool:
    headers = {str(k).lower(): str(v).lower() for k, v in (headers or {}).items()}
    text = html.lower()
    marker = any(
        s in text
        for s in (
            'id="challenge-running"',
            "cf_chl_opt",
            'id="challenge-form"',
        )
    )
    return (
        headers.get("cf-mitigated") == "challenge"
        or title.strip().lower() == "just a moment..."
        or marker
    )
