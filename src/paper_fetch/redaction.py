"""Dependency-light credential-name and diagnostic-text redaction rules."""

from __future__ import annotations

import functools
import re
from collections.abc import Iterable
from urllib.parse import unquote

_PASSWORD = re.compile(
    r"(\bpassword\s*:\s*)(?!\[REDACTED\])([^\s,;<>&\"']+?)(?=[.?!]?(?:[,;<>]|$)|[.?!]\s)",
    re.I,
)
_ASSIGNMENT = re.compile(
    r"(?i)(?:\bbearer(?:</(?:bold|strong|b)>)?\s+(?!of\s+\w)(?:[A-Za-z0-9_.~-]+|<)|"
    r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----|"
    r"(?:authorization|set-cookie|cookie|(?:access|csrf|refresh|auth)[_-]?token|"
    r"(?:api|access|signing)[_-]?key|session[_-]?id|storage[-_]?state|"
    r"browser[-_]?context[-_]?seed|x-amz-signature|\bview_only)[\"']?\s*[:=]|"
    r"\bpassword[\"']?\s*[:=](?!\s*\[REDACTED\])|"
    r"[\"'](?:user|account|currentuser|session|session_id|token|storage_state|csrf|xsrf)[\"']\s*:)"
)
# These lexical examples are allowed only inside publisher article text or code.
_TERM = re.compile(r"""(?i)["'](?:user|token)["']\s*:\s*(?:""|''|(?=and\b|or\b|$))""")
_BEARER = re.compile(
    r"(?i)(\b(?:authorization\s*:\s*)?bearer\s+)(?!of\s+\w)"
    r"[a-z0-9._~+/-]+?=*(?=[.?!]?(?:\s|[,;<>]|$))"
)
_PROMPT = re.compile(r"(?i)\b(?:password\s*:|(?:authorization\s*:\s*)?bearer)\s*$")

# PNAS embeds signed playback and thumbnail paths in the video widget.
_VIDEO_TOKEN = re.compile(
    r"(//videodelivery\.net/)eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+(?=/)"
)
# URL parameters have an explicit field boundary. Scientific names containing a
# security word (e.g. tokenizer) and SICI's ';2' are not credentials.
_URL_SECRET = re.compile(
    r"j?session(?:[-_]?id)?|sid|cookie|(?:access|refresh|auth|id|csrf|xsrf)?[-_]?token|"
    r"(?:awsaccesskeyid|api[-_]?key|access[-_]?key|key)|auth(?:orization)?|"
    r"passw(?:or)?d|credential|signature|sig|policy|key-pair-id|jwt|secret|csrf|xsrf|view_only|"
    r"x-(?:amz|goog)-[a-z0-9-]+|t:state:client",
    re.I,
)
_MATRIX = re.compile(
    r"(?<!&amp)(?<!&#38)(?<!&#x26);([^;/=?#\s\"'<>]+)=[^;/?#\s\"'<>]*", re.I
)
_QUERY = re.compile(r"(?<!&)[?#](?:&#(?:0*38|x0*26);|[^\s\"'<>#)])+", re.I)
_SEPARATOR = re.compile(r"(&(?:amp;|#(?:0*38|x0*26);)?)", re.I)
_CREDENTIALS = re.compile(r"(?i)((?:https:|http:)?//)[^/?#\s\"'<>]*@")

_CREDENTIAL_NAME_TOKENS = (
    "KEY",
    "TOKEN",
    "SECRET",
    "PASSWORD",
    "COOKIE",
    "MAILTO",
)
_DIAGNOSTIC_URL_USERINFO_RE = re.compile(
    r"(?P<scheme>https?://)[^/\s\"'<>?#@]+@", re.IGNORECASE
)
_DIAGNOSTIC_URL_IN_TEXT_RE = re.compile(
    r"(?P<base>(?:https?://|/)[^\s\"'<>?]+)\?[^\s\"'<>]*",
    re.IGNORECASE,
)
_DIAGNOSTIC_FRAGMENT_IN_TEXT_RE = re.compile(
    r"(?P<base>(?:https?://|/)[^\s\"'<>#]+)#[^\s\"'<>]*",
    re.IGNORECASE,
)
_BASE_DIAGNOSTIC_SECRET_NAMES = frozenset(
    {
        "signing_key",
        "signing-key",
        "access_token",
        "view_only",
        "refresh_token",
        "auth_token",
        "csrf_token",
        "session_id",
        "sessionid",
        "jsessionid",
        "x-amz-signature",
        "signature",
        "token",
        "api_key",
        "api-key",
        "apikey",
        "access_key",
        "access-key",
        "authorization",
        "proxy-authorization",
        "cookie",
        "set-cookie",
        "password",
    }
)


def is_ccdc_deposition_query(match: re.Match[str]) -> bool:
    """RSC's public CCDC search links use sid=RSCJ as their publisher code."""
    if not match[0].endswith("sid=RSCJ"):
        return False
    url = "https://www.ccdc.cam.ac.uk/structures/search"
    start = match.start() - len(url)
    return (
        start >= 0
        and match.string[start : match.start()] == url
        and (start == 0 or match.string[start - 1] in " \t\r\n(\"'<")
        and match.string[match.end() : match.end() + 1] != "#"
        and re.fullmatch(
            r"\?pid=ccdc:[0-9]+&issn=[0-9]{4}-[0-9]{3}[0-9X]&id=doi:10\.1039/[a-zA-Z0-9]+&sid=RSCJ",
            match[0].replace("&amp;", "&"),
        )
        is not None
    )


def redact_url_parameters(
    text: str, *, redaction_lines: list[int] | None = None
) -> str:
    def record(match: re.Match[str], value: str) -> str:
        if redaction_lines is not None and match[0] != value:
            redaction_lines.append(match.string.count("\n", 0, match.start()) + 1)
        return value

    def query(match: re.Match[str]) -> str:
        raw = match[0]
        if "=" not in raw or is_ccdc_deposition_query(match):
            return raw
        retained: list[str] = []
        separator = raw[0]
        fields = _SEPARATOR.split(raw[1:])
        cookie_error = any(
            unquote(item) == "error=cookies_not_supported" for item in fields
        )
        for part in fields:
            if part.startswith("&"):
                if retained:
                    separator = part
                continue
            name, sep, _ = part.partition("=")
            key = unquote(name)
            if sep and (_URL_SECRET.fullmatch(key) or (cookie_error and key == "code")):
                continue
            retained.append(separator + part)
        return record(match, "".join(retained))

    text = _VIDEO_TOKEN.sub(lambda m: record(m, m[1] + "[redacted]"), text)
    text = _CREDENTIALS.sub(lambda m: record(m, m[1]), text)
    text = _MATRIX.sub(
        lambda m: record(m, "") if _URL_SECRET.fullmatch(unquote(m[1])) else m[0], text
    )
    return _QUERY.sub(query, text)


def redact_prose(value: str) -> str:
    """Edit a visible field locally. Credentials with unknown bounds never leave this run."""
    if not (
        "=" in value
        or ":" in value
        or "//" in value
        or "-----" in value
        or "bearer" in value.casefold()
    ):
        return value
    if "=" in value or "//" in value:
        value = redact_url_parameters(value)
    if ":" in value:
        value = _PASSWORD.sub(r"\1[REDACTED]", value)
    # A visible authorization value may be isolated, but even a bounded
    # occurrence blocks source snapshots. Never apply this edit to raw bytes.
    if "bearer" in value.casefold():
        value = _BEARER.sub(r"\1[REDACTED]", value)
    if _ASSIGNMENT.search(
        _TERM.sub(
            " ", re.sub(r"(?i)\bauthorization\s*:\s*bearer\s+\[REDACTED\]", " ", value)
        )
    ):
        return "[REDACTED]"
    return value


class ProseRedactor:
    """Keep the prompt across markup such as <b>Password:</b> VALUE."""

    prefix = ""

    def __call__(self, value: str) -> str:
        if not value.strip():
            return value
        prefix, self.prefix = self.prefix, ""
        if value.rstrip().casefold().endswith((":", "bearer")) and (
            cue := _PROMPT.search(value)
        ):
            self.prefix = cue[0] + " "
            return redact_prose(value[: cue.start()]) + cue[0]
        if prefix:
            edited = redact_prose(prefix + value)
            return edited.removeprefix(prefix)
        return redact_prose(value)


def is_sensitive_configuration_name(name: str) -> bool:
    """Return whether an environment/configuration name may hold a secret."""

    normalized = str(name or "").upper()
    return normalized == "VIEW_ONLY" or any(
        token in normalized for token in _CREDENTIAL_NAME_TOKENS
    )


@functools.cache
def _diagnostic_secret_assignment_re(
    additional_names: tuple[str, ...],
) -> re.Pattern[str]:
    names = _BASE_DIAGNOSTIC_SECRET_NAMES | frozenset(additional_names)
    name_pattern = "|".join(
        re.escape(name) for name in sorted(names, key=len, reverse=True)
    )
    return re.compile(
        rf"(?P<name>\b(?:{name_pattern})\b[\"']?\s*[=:]\s*[\"']?\s*)"
        r"(?:(?:basic|bearer)\s+)?(?:\[redacted\]|[^\s&;,\"'<>}\]]+)",
        re.IGNORECASE,
    )


def redact_text_for_diagnostics(
    value: str,
    *,
    additional_secret_names: Iterable[str] = (),
) -> str:
    """Remove URL userinfo, queries, fragments, and credential assignments."""

    text = str(value or "")
    text = _DIAGNOSTIC_URL_USERINFO_RE.sub(r"\g<scheme>", text)
    text = _DIAGNOSTIC_URL_IN_TEXT_RE.sub(
        lambda match: f"{match.group('base')}?[redacted]",
        text,
    )
    text = _DIAGNOSTIC_FRAGMENT_IN_TEXT_RE.sub(
        lambda match: match.group("base"),
        text,
    )
    text = redact_url_parameters(text)
    text = re.sub(r"(?i)\bbearer\s+[a-z0-9._~+/-]+=*", "[redacted]", text)
    normalized_names = tuple(
        sorted(
            {
                str(name).strip().lower()
                for name in additional_secret_names
                if str(name).strip()
            }
        )
    )
    return _diagnostic_secret_assignment_re(normalized_names).sub(
        lambda match: f"{match.group('name')}[redacted]",
        text,
    )


__all__ = [
    "is_sensitive_configuration_name",
    "redact_prose",
    "redact_text_for_diagnostics",
    "redact_url_parameters",
]
