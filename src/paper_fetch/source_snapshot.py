"""Selected source inputs. No article, provider session or extraction cache is serialized."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from email.message import Message
from html import escape, unescape
from html.parser import HTMLParser
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote

from .metadata.types import FulltextLink, ProviderMetadata, ReferenceMetadata
from .publication_dates import PublicationDate

if TYPE_CHECKING:
    from .providers._errors import ProviderContent

# Credentials can occur in absolute URLs, relative links and HTML-escaped query strings.
_PRIVATE = re.compile(
    r"cookie|authorization|csrf|xsrf|passw(?:or)?d|secret|(?:access|auth|id|refresh)?[-_]?token|"
    r"session(?:id)?|(?:x-amz|x-goog)-|signature|^sig$|^policy$|key-pair-id|"
    r"(?:api|access)[-_]?key|credential|"
    r"storage[-_]?state|browser[-_]?context|account|user(?:[-_]?(?:name|id|info|email))?$|"
    r"(?:^|[-_])(?:auth|jwt|sid|csrfmiddlewaretoken)$",
    re.I,
)
# PNAS embeds signed playback and thumbnail paths in the video widget.
_VIDEO_TOKEN = re.compile(
    r"(//videodelivery\.net/)eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+(?=/)"
)
_QUERY = re.compile(r"[?#][^\s\"'<>#)]+")
_CREDENTIALS = re.compile(r"(?i)((?:https:|http:)?//)[^/?#\s\"'<>]*@")
_ASSIGNMENT = re.compile(
    r"(?i)(?:bearer\s+[A-Za-z0-9_.~-]+|(?:authorization|set-cookie|cookie|"
    r"(?:access|csrf|refresh|auth)[_-]?token|(?:api|access)[_-]?key|sessionid|password|"
    r"storage[-_]?state|browser[-_]?context[-_]?seed|x-amz-signature)[\"']?\s*[:=]|"
    r"[\"'](?:user|account|currentuser|session|session_id|token|storage_state|csrf|xsrf)[\"']\s*:)"
)


def public_text(text: str) -> str:
    def query(match: re.Match[str]) -> str:
        for part in unescape(match[0][1:]).split("&"):
            name, sep, _ = part.partition("=")
            if sep and (_PRIVATE.search(unquote(name)) or name.lower() == "key"):
                return ""
        return match[0]

    text = _VIDEO_TOKEN.sub(r"\1[redacted]", text)
    return _QUERY.sub(query, _CREDENTIALS.sub(r"\1", text))


def public_data(value: Any) -> Any:
    """Sanitize provider-specific input projections, including URLs in lists."""
    if isinstance(value, Mapping):
        return {
            key: public_data(item)
            for key, item in value.items()
            if not _PRIVATE.search(str(key))
        }
    if isinstance(value, (list, tuple)):
        return [public_data(item) for item in value]
    if isinstance(value, str):
        value = public_text(value)
        return "" if _ASSIGNMENT.search(value) else value
    return value


def source_metadata(metadata: Mapping[str, Any]) -> dict[str, Any]:
    """Take a detached, field-limited copy before passing metadata to a provider."""
    nested = {
        "publication_dates": PublicationDate.__annotations__,
        "references": ReferenceMetadata.__annotations__,
        "fulltext_links": FulltextLink.__annotations__,
        "relations": {"relation", "type", "id", "id_type", "doi", "label", "title"},
        "update_to": {"type", "doi", "label", "updated", "date"},
    }
    result: dict[str, Any] = {}
    for key in ProviderMetadata.__annotations__.keys() & metadata.keys():
        value = metadata[key]
        if key == "provider_identifiers" and isinstance(value, Mapping):
            result[key] = {
                k: v
                for k, v in value.items()
                if k
                in {
                    "pii",
                    "arxiv_id",
                    "article_number",
                    "pmid",
                    "pmcid",
                    "arnumber",
                    "doi",
                }
                and isinstance(v, str)
            }
        elif isinstance(value, (list, tuple)):
            if key in nested:
                result[key] = [
                    {
                        k: v
                        for k, v in item.items()
                        if k in nested[key] and isinstance(v, (str, int, type(None)))
                    }
                    for item in value
                    if isinstance(item, Mapping)
                ]
            else:
                result[key] = [v for v in value if isinstance(v, str)]
        elif isinstance(value, (str, bool, int, type(None))):
            result[key] = value
    return public_data(result)


class _PageFilter(HTMLParser):
    """Remove session-bearing markup without reserializing article text or MathML."""

    def __init__(self, text: str):
        super().__init__(convert_charrefs=False)
        self.source = text
        self.lines = [0, *(m.end() for m in re.finditer("\n", text))]
        self.edits: list[tuple[int, int, str]] = []
        self.script_start: int | None = None
        self.linked_data = False

    def source_offset(self) -> int:
        line, col = self.getpos()
        return self.lines[line - 1] + col

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        start = self.source_offset()
        tag_text = self.get_starttag_text()
        assert tag_text is not None
        end = start + len(tag_text)
        kind = (fields.get("type") or "").lower()
        if tag == "script":
            self.linked_data = kind == "application/ld+json"
        if tag == "script" and not (
            kind.startswith("math/tex")
            or kind in {"application/mathml+xml", "application/ld+json"}
        ):
            self.script_start = start
            return
        if (tag == "input" and kind in {"hidden", "password"}) or (
            tag in {"input", "meta"}
            and _PRIVATE.search(
                fields.get("name")
                or fields.get("property")
                or fields.get("http-equiv")
                or ""
            )
        ):
            self.edits.append((start, end, ""))
            return
        kept = [
            (k, v)
            for k, v in attrs
            if not (
                k.startswith("on")
                or k in {"nonce", "srcdoc"}
                or _PRIVATE.search(k)
                or (
                    v
                    and (
                        v.lstrip().lower().startswith("javascript:")
                        or _ASSIGNMENT.search(public_text(v))
                    )
                )
            )
        ]
        kept = [(k, public_text(v) if v else v) for k, v in kept]
        if kept != attrs:
            out = "".join(
                f' {key}="{escape(value)}"' if value is not None else f" {key}"
                for key, value in kept
            )
            close = "/>" if tag_text.endswith("/>") else ">"
            self.edits.append((start, end, f"<{tag}{out}{close}"))

    def handle_data(self, data):
        if self.linked_data:
            try:
                original = json.loads(data)
            except ValueError:
                if _PRIVATE.search(data):
                    raise ValueError("Unsafe embedded metadata") from None
                return
            clean = public_data(original)
            if clean != original:
                start = self.source_offset()
                self.edits.append(
                    (start, start + len(data), json.dumps(clean, ensure_ascii=False))
                )

    def handle_endtag(self, tag):
        if tag == "script":
            self.linked_data = False
        if tag == "script" and self.script_start is not None:
            end = self.source.index(">", self.source_offset()) + 1
            self.edits.append((self.script_start, end, ""))
            self.script_start = None

    def handle_comment(self, data):
        if _PRIVATE.search(data):
            start = self.source_offset()
            self.edits.append((start, self.source.index("-->", start) + 3, ""))

    def filtered(self) -> str:
        self.feed(self.source)
        self.close()
        if self.script_start is not None:
            raise ValueError("Unclosed script in source")
        pieces: list[str] = []
        pos = 0
        for start, end, replacement in self.edits:
            pieces.extend((self.source[pos:start], replacement))
            pos = end
        pieces.append(self.source[pos:])
        return "".join(pieces)


def mime_charset(content_type: str) -> tuple[str, str]:
    message = Message()
    message["Content-Type"] = content_type
    return message.get_content_type(), message.get_content_charset() or "utf-8"


def sanitized_source(body: bytes, representation: str, charset: str = "utf-8") -> bytes:
    if representation in {"pdf", "image"}:
        return body
    original = body.decode(charset)
    text = _PageFilter(original).filtered() if representation == "html" else original
    text = public_text(text)
    if _ASSIGNMENT.search(text):
        raise ValueError("Cannot safely retain source")
    return body if text == original else text.encode(charset)


@dataclass
class SourceInputs:
    """Only original input or named evidence acquired separately from the article."""

    primary: bytes | None = None
    parameters: dict[str, Any] = field(default_factory=dict)
    resources: dict[str, bytes] = field(default_factory=dict)

    def add_json(self, name: str, value: Any) -> None:
        self.resources[name] = json.dumps(
            public_data(value), ensure_ascii=False, sort_keys=True
        ).encode()


browser_inputs: ContextVar[SourceInputs | None] = ContextVar(
    "browser_source_inputs", default=None
)


@dataclass(frozen=True)
class SourceSnapshotBundle:
    info: dict[str, Any]
    metadata: dict[str, Any]
    primary: bytes | None
    resources: dict[str, bytes]
    # Source-archive images may have no HTML URL. Their occurrence IDs are
    # needed again before the article model can be assembled on replay.
    recovered_images: tuple[Mapping[str, Any], ...] = field(default=(), repr=False)

    def with_recovered_images(
        self, assets: Sequence[Mapping[str, Any]]
    ) -> SourceSnapshotBundle:
        recovered = tuple(a for a in assets if a.get("source_kind") == "arxiv_source")
        return replace(self, recovered_images=recovered) if recovered else self

    @classmethod
    def capture(
        cls,
        provider: str,
        doi: str,
        metadata: dict[str, Any],
        content: ProviderContent,
        *,
        viewer_pages: Mapping[str, tuple[str, str]] | None = None,
    ) -> SourceSnapshotBundle:
        from .targeted_assets import _representation

        inputs = content.source_inputs or SourceInputs()
        representation = _representation(content)
        mime, charset = mime_charset(content.content_type)
        if not representation and mime == "text/plain" and provider == "elsevier":
            representation = "text"
        parameters = {
            k: v
            for k, v in inputs.parameters.items()
            if k
            in {
                "landing_url",
                "reference_count",
                "article_number",
                "requested_url",
                "multimedia_url",
                "journal_path",
                "discovery_reason",
                "tables",
                "table_csv",
                "body_url",
                "arxiv_id",
                "supplementary_pages",
            }
        }
        metadata = source_metadata(metadata)
        if failure := content.diagnostics.get("html_failure"):
            if isinstance(failure, Mapping):
                parameters["html_failure"] = {
                    k: failure[k]
                    for k in (
                        "code",
                        "message",
                        "reason",
                        "failure_code",
                        "error_category",
                    )
                    if isinstance(failure.get(k), str)
                }
        info = public_data(
            dict(
                schema_version=2,
                provider=provider,
                doi=doi,
                route_kind=content.route_kind,
                route_name=content.route_name,
                representation=representation,
                source_url=content.source_url,
                content_type=mime,
                charset=charset if representation != "pdf" else None,
                parameters=parameters,
            )
        )
        try:
            if not representation:
                raise ValueError("Unknown source representation")
            original = inputs.primary if inputs.primary is not None else content.body
            primary = sanitized_source(original, representation, charset)
            resources = {}
            if viewer_pages:
                viewers = []
                for i, (requested, (final, html)) in enumerate(
                    sorted(viewer_pages.items()), 1
                ):
                    name = f"viewer-{i}.html"
                    evidence = public_data(
                        {"requested_url": requested, "final_url": final}
                    )
                    try:
                        resources[name] = sanitized_source(html.encode(), "html")
                        evidence["name"] = name
                    except ValueError:
                        evidence["unavailable"] = "unsafe_to_retain"
                    viewers.append(evidence)
                info["parameters"]["viewer_pages"] = viewers
            if (
                provider == "tandf"
                and representation == "html"
                and b"tandf.tfviewerdata" in original
            ):
                from .providers._tandf_tables import public_viewer_data

                if viewer := public_viewer_data(original.decode(charset)):
                    resources["viewer.json"] = json.dumps(
                        viewer, ensure_ascii=False
                    ).encode()
            for name, body in inputs.resources.items():
                kind = name.rsplit(".", 1)[-1]
                try:
                    resources[name] = sanitized_source(body, kind)
                except (ValueError, LookupError):
                    if provider != "iop" or not name.startswith("iop-data-"):
                        raise
        except (ValueError, LookupError):
            info["replay_capabilities"] = {
                "body": False,
                "level": 0,
                "reason": "source_not_safely_replayable",
            }
            return cls(info, metadata, None, {})
        info["replay_capabilities"] = {"body": True, "level": 2 if resources else 1}
        if provider == "iop" and parameters.get("supplementary_pages"):
            info["replay_capabilities"]["supplementary"] = all(
                entry["name"] in resources
                for entry in parameters["supplementary_pages"]
            )
        return cls(info, metadata, primary, resources)
