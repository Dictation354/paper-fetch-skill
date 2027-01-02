"""Selected source inputs. No article, provider session or extraction cache is serialized."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field, replace
from email.message import Message
from html import escape, unescape
from html.parser import HTMLParser
from typing import TYPE_CHECKING, Any

from .extraction.source_ledger import DocumentSources, Resource, SourceRef
from .metadata.types import (
    FulltextLink,
    ProviderMetadata,
    ReferenceMetadata,
    update_relation,
)
from .publication_dates import PublicationDate
from .redaction import (
    _ASSIGNMENT,
    _PASSWORD,
    _TERM,
    is_sensitive_configuration_name,
    redact_text_for_diagnostics,
    redact_url_parameters,
)

if TYPE_CHECKING:
    from .providers._errors import ProviderContent
    from .workflow.acceptance.fidelity import SnapshotStatus

# Credentials can occur in absolute URLs, relative links and HTML-escaped query strings.
_PRIVATE = re.compile(
    r"cookie|authorization|csrf|xsrf|passw(?:or)?d|secret|(?:access|auth|id|refresh)?[-_]?token|"
    r"session(?:id)?|(?:x-amz|x-goog)-|signature|^sig$|^policy$|key-pair-id|"
    r"(?:api|access)[-_]?key|credential|^view_only$|^data-(?:videoaccess|delayedaccesscode)$|"
    r"storage[-_]?state|browser[-_]?context|account|user(?:[-_]?(?:name|id|info|email))?$|"
    r"(?:^|[-_])(?:auth|jwt|sid|csrfmiddlewaretoken)$",
    re.I,
)
_COMMENT_FIELD = re.compile(r"""(?<![\w-])([\w-]+)["']?\s*[:=]""")
_PASSWORD_TAIL = re.compile(r"(?i)</(?:b|strong|bold)>([^<&]+)")
_ATTR = re.compile(r"""\s+([^\s=<>/]+)(?:\s*=\s*("[^"]*"|'[^']*'|[^\s>]*))?""")
_VOID = frozenset(
    "area base br col embed hr img input link meta param source track wbr".split()
)


def public_data(
    value: Any, *, redactions: list[str] | None = None, path: str = ""
) -> Any:
    """Sanitize provider-specific input projections, including URLs in lists."""
    if isinstance(value, Mapping):
        output = {}
        for key, item in value.items():
            child = path + "/" + str(key).replace("~", "~0").replace("/", "~1")
            if _PRIVATE.search(str(key)):
                if redactions is not None:
                    if not re.fullmatch(r"[a-zA-Z0-9_.-]+", str(key)):
                        raise ValueError("Cannot safely retain source")
                    redactions.append(child)
                continue
            output[key] = public_data(item, redactions=redactions, path=child)
        return output
    if isinstance(value, (list, tuple)):
        return [
            public_data(item, redactions=redactions, path=f"{path}/{index}")
            for index, item in enumerate(value)
        ]
    if isinstance(value, str):
        retained = redact_url_parameters(value)
        if _ASSIGNMENT.search(retained):
            if redactions is not None:
                raise ValueError("Cannot safely retain source")
            return ""
        if retained != value and redactions is not None:
            redactions.append(path)
        return retained
    return value


def public_diagnostics(value: Any, *, compact_body_metrics: bool = False) -> Any:
    from .models.schema import Section
    from .models.segments import Segment

    # Provider diagnostics can include structured abstracts and reference text.
    if isinstance(value, Section | Segment):
        value = asdict(value)
    if isinstance(value, dict):
        return {
            str(k): public_diagnostics(
                {
                    key: item
                    for key, item in v.items()
                    if key not in {"text", "abstract_text"}
                }
                if compact_body_metrics and k == "body_metrics" and isinstance(v, dict)
                else v,
                compact_body_metrics=compact_body_metrics,
            )
            for k, v in value.items()
            if not is_sensitive_configuration_name(str(k))
            and str(k).lower()
            not in {
                "authorization",
                "proxy-authorization",
                "browser_context_seed",
                "storage_state",
                "headers",
                "body",
                "eletters_markdown",
            }
        }
    if isinstance(value, (list, tuple)):
        return [
            public_diagnostics(item, compact_body_metrics=compact_body_metrics)
            for item in value
        ]
    if isinstance(value, str) and value:
        # A bounded Authorization header can be removed without discarding the
        # surrounding error. Ambiguous state still goes through public_data.
        text = re.sub(
            r"(?i)\b(?:proxy-)?authorization\s*:\s*(?:basic|bearer)\s+[a-z0-9._~+/-]+=*(?=\s|$)",
            "[redacted]",
            value,
        )
        return public_data(redact_text_for_diagnostics(text)) or "[redacted]"
    return value


def source_metadata(metadata: Mapping[str, Any]) -> dict[str, Any]:
    """Take a detached, field-limited copy before passing metadata to a provider."""
    nested = {
        "publication_dates": PublicationDate.__annotations__,
        "references": ReferenceMetadata.__annotations__,
        "fulltext_links": FulltextLink.__annotations__,
        "relations": {
            "kind",
            "source",
            "relation",
            "type",
            "id",
            "id_type",
            "doi",
            "label",
            "title",
        },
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
            if key == "update_to":
                result[key] = [
                    update_relation(item) for item in value if isinstance(item, Mapping)
                ]
            elif key in nested:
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
        self.scientific: list[str] = []
        self.redactions: list[tuple[int, int]] = []
        self.terms: list[tuple[int, int]] = []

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
        if (
            not tag_text.endswith("/>")
            and tag not in _VOID
            and tag in {"article", "abstract", "code", "pre", "article-body", "table"}
        ):
            self.scientific.append(tag)
        if tag == "script":
            self.linked_data = kind == "application/ld+json"
        if tag == "script" and not (
            kind.startswith("math/tex")
            or kind in {"application/mathml+xml", "application/ld+json"}
        ):
            if tag_text.endswith("/>"):
                self.edits.append((start, end, ""))
            else:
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
        # Keep untouched attribute spelling and XML case, including MathML.
        spans = None
        for index, (k, v) in enumerate(attrs):
            clean = redact_url_parameters(v) if v else v
            remove = (
                k.startswith("on")
                or k in {"nonce", "srcdoc"}
                or _PRIVATE.search(k)
                or (
                    clean
                    and (
                        clean.lstrip().lower().startswith("javascript:")
                        or _ASSIGNMENT.search(clean)
                    )
                )
            )
            if not remove and v == clean:
                continue
            if spans is None:
                spans = list(_ATTR.finditer(tag_text))
                if [m[1].lower() for m in spans] != [name for name, _ in attrs]:
                    raise ValueError("Ambiguous source attribute boundaries")
            span = spans[index]
            if remove:
                self.edits.append((start + span.start(), start + span.end(), ""))
                if k in {"data-videoaccess", "data-delayedaccesscode"}:
                    self.redactions.append((start + span.start(1), start + span.end()))
            else:
                self.edits.append(
                    (start + span.start(2), start + span.end(2), f'"{escape(clean)}"')
                )

    def handle_data(self, data):
        if self.script_start is not None:
            return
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
        elif self.scientific:
            offset = self.source_offset()
            field = data
            base = offset
            if data.strip().casefold() == "password:" and (
                tail := _PASSWORD_TAIL.match(self.source, offset + len(data))
            ):
                # A styled label, e.g. <bold>Password:</bold> value. The
                # source offsets still refer to the original character stream.
                field += tail[1]
                base = tail.start(1) - len(data)
                if re.match(r"\s*\[REDACTED\](?=[.?!,;\s]|$)", tail[1]):
                    self.terms.append((offset, offset + len(data)))
            for match in _PASSWORD.finditer(field):
                if match.start() >= len(data):
                    break
                start, end = base + match.start(2), base + match.end(2)
                # An entity can split handle_data; a partial value cannot be isolated.
                if self.source[end : end + 1] == "&":
                    continue
                if base != offset:
                    self.terms.append((offset, offset + len(data)))
                self.redactions.append((start, end))
                self.edits.append((start, end, "[REDACTED]"))
            self.terms.extend(
                (offset + m.start(), offset + m.end()) for m in _TERM.finditer(data)
            )

    def handle_endtag(self, tag):
        if self.scientific and self.scientific[-1] == tag:
            self.scientific.pop()
        if tag == "script":
            self.linked_data = False
        if tag == "script" and self.script_start is not None:
            end = self.source.index(">", self.source_offset()) + 1
            self.edits.append((self.script_start, end, ""))
            self.script_start = None

    def handle_comment(self, data):
        # XML articles can embed complete alternate bibliographies in comments.
        # A citation mentioning a spectral signature is ordinary scholarly text.
        plain = unescape(data)
        if (
            _ASSIGNMENT.search(plain)
            or any(_PRIVATE.search(key) for key in _COMMENT_FIELD.findall(plain))
            or any(
                name.lower() == "name" and _PRIVATE.search(value.strip("\"'"))
                for name, value in _ATTR.findall(plain)
            )
        ):
            start = self.source_offset()
            self.edits.append((start, self.source.index("-->", start) + 3, ""))

    def filtered(self) -> str:
        self.feed(self.source)
        self.close()
        if self.script_start is not None:
            raise ValueError("Unclosed script in source")
        pieces: list[str] = []
        inspect: list[str] = []
        pos = 0
        edits = self.edits + [(start, end, None) for start, end in self.terms]
        for start, end, replacement in sorted(edits, key=lambda edit: edit[0]):
            if start < pos:
                raise ValueError("Overlapping security edits")
            original = self.source[pos:start]
            pieces.extend(
                (
                    original,
                    self.source[start:end] if replacement is None else replacement,
                )
            )
            inspect.extend((original, replacement if replacement is not None else " "))
            pos = end
        pieces.append(self.source[pos:])
        inspect.append(self.source[pos:])
        if _ASSIGNMENT.search(unescape("".join(inspect))):
            raise ValueError("Cannot safely retain source")
        return "".join(pieces)


def mime_charset(content_type: str) -> tuple[str, str]:
    message = Message()
    message["Content-Type"] = content_type
    return message.get_content_type(), message.get_content_charset() or "utf-8"


def sanitized_source(
    body: bytes,
    representation: str,
    charset: str = "utf-8",
    *,
    security_redactions: list[dict[str, Any]] | None = None,
    resource_id: str = "primary",
    html_content: tuple[bytes, bytes] | None = None,
) -> bytes:
    if representation == "image":
        from .extraction.image_payloads import image_dimensions_from_bytes

        if not image_dimensions_from_bytes(body):
            raise ValueError("Invalid image response")
        return body
    if representation == "pdf":
        return body
    original = body.decode(charset)
    if representation == "json":
        paths: list[str] = []
        payload = json.loads(original)
        if html_content is None:
            data = public_data(payload, redactions=paths)
        else:
            # Innovation's JSON envelope contains the same document as primary.
            # Preserve member order and reuse the one filtered HTML response.
            before, after = html_content
            if (
                not isinstance(payload, dict)
                or payload.get("htmlContent") != before.decode()
            ):
                raise ValueError("Mismatched source document")
            data = {}
            for key, value in payload.items():
                if key == "htmlContent":
                    data[key] = after.decode()
                    if before != after:
                        paths.append("/htmlContent")
                else:
                    data.update(public_data({key: value}, redactions=paths))
        text = json.dumps(data, ensure_ascii=False) if paths else original
        if _ASSIGNMENT.search(text):
            raise ValueError("Cannot safely retain source")
        if security_redactions is not None:
            security_redactions.extend(
                dict(
                    resource_id=resource_id,
                    role="security_redaction",
                    node_path=path,
                    ordinal=i,
                )
                for i, path in enumerate(paths)
            )
        return text.encode(charset)
    lines: list[int] = []
    text = redact_url_parameters(original, redaction_lines=lines)
    if representation in {"html", "xml"}:
        page = _PageFilter(text)
        text = page.filtered()
        lines.extend(
            page.source.count("\n", 0, start) + 1 for start, _ in page.redactions
        )
    elif _ASSIGNMENT.search(text):
        raise ValueError("Cannot safely retain source")
    if security_redactions is not None:
        security_redactions.extend(
            dict(
                resource_id=resource_id, role="security_redaction", line=line, ordinal=i
            )
            for i, line in enumerate(sorted(lines))
        )
    return body if text == original else text.encode(charset)


@dataclass
class SourceInputs:
    """Only original input or named evidence acquired separately from the article."""

    primary: bytes | None = None
    parameters: dict[str, Any] = field(default_factory=dict)
    resources: dict[str, bytes] = field(default_factory=dict)
    sources: DocumentSources = field(
        default_factory=DocumentSources, repr=False, compare=False
    )

    def record_html(self, html_text: str, source_url: str) -> None:
        self.primary = html_text.encode()
        self.sources.add(Resource("primary", "html", self.primary, source_url))

    def merge_children(self, inputs: SourceInputs) -> None:
        """Adopt original responses obtained before the primary document was selected."""
        if self.sources.resources.keys() & inputs.sources.resources.keys():
            raise ValueError("Duplicate source resource")
        self.parameters.update(inputs.parameters)
        self.resources.update(inputs.resources)
        self.sources.requests.update(inputs.sources.requests)
        self.sources.resources.update(inputs.sources.resources)
        self.sources.roots.update(inputs.sources.roots)
        self.sources.ledgers.update(inputs.sources.ledgers)
        self.sources.attachments.update(inputs.sources.attachments)

    def add_resource(
        self,
        name: str,
        body: bytes,
        url: str,
        kind: str,
        *,
        request_url: str = "",
        parent: SourceRef | None = None,
        root: Any = None,
    ) -> None:
        if parent is None:
            parent = self.sources.request(name, request_url or url)
        self.sources.add(
            Resource("subresources/" + name, kind, body, url, parent, request_url),
            root=root,
        )
        self.resources[name] = body

    def add_json(self, name: str, value: Any, *, url: str | None = None) -> None:
        body = json.dumps(
            public_data(value), ensure_ascii=False, sort_keys=True
        ).encode()
        if url is not None:
            self.add_resource(name, body, url, "json")
        else:
            self.resources[name] = body


browser_inputs: ContextVar[SourceInputs | None] = ContextVar(
    "browser_source_inputs", default=None
)


@dataclass(frozen=True)
class SourceSnapshotBundle:
    info: dict[str, Any]
    metadata: dict[str, Any] = field(repr=False)
    primary: bytes | None = field(repr=False)
    resources: dict[str, bytes] = field(repr=False)
    # Source-archive images may have no HTML URL. Their occurrence IDs are
    # needed again before the article model can be assembled on replay.
    recovered_images: tuple[Mapping[str, Any], ...] = field(default=(), repr=False)
    # Primary-page fields are produced at capture and have no separate response.
    # Keep their checked bytes until binding. The archive binds all members by SHA.
    projected_fields: Mapping[str, bytes] = field(
        default_factory=dict, kw_only=True, repr=False, compare=False
    )

    def digest(self) -> str:
        """Bind the checked source bytes and replay parameters before staging."""
        primary = (
            hashlib.sha256(self.primary).hexdigest()
            if self.primary is not None
            else None
        )
        members = {
            name: hashlib.sha256(value).hexdigest()
            for name, value in self.resources.items()
        }
        fields = [self.info, self.metadata, primary, members]
        return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()

    def with_recovered_images(
        self, assets: Sequence[Mapping[str, Any]]
    ) -> SourceSnapshotBundle:
        from .providers._registry import browser_asset_policy

        kind = browser_asset_policy(self.info.get("provider")).recovered_source
        recovered = tuple(a for a in assets if kind and a.get("source_kind") == kind)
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
        from .providers._registry import optional_provider_bundle

        policy = optional_provider_bundle(provider)
        if (
            not representation
            and mime == "text/plain"
            and policy
            and policy.plain_text_source
        ):
            representation = "text"
        keys = policy.snapshot_parameters if policy else ()
        parameters = {
            k: v
            for k, v in inputs.parameters.items()
            if k in keys or k == "viewer_pages"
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
            redactions: list[dict[str, Any]] = []
            primary = sanitized_source(
                original, representation, charset, security_redactions=redactions
            )
            resources = {}
            projected = {}
            unavailable = []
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
                        resources[name] = sanitized_source(
                            html.encode(),
                            "html",
                            security_redactions=redactions,
                            resource_id="subresources/" + name,
                        )
                        evidence["name"] = name
                    except ValueError:
                        evidence["unavailable"] = "unsafe_to_retain"
                        unavailable.append(name)
                    viewers.append(evidence)
                info["parameters"]["viewer_pages"] = viewers
            if representation == "html":
                from .providers._registry import browser_page_policy

                if project := browser_page_policy(provider).public_article_fields:
                    root = inputs.sources.roots.get("primary")
                    if root is None:
                        from bs4 import BeautifulSoup

                        from .extraction.html.parsing import choose_parser

                        root = BeautifulSoup(original.decode(charset), choose_parser())
                    for name, fields in project(root, content.source_url).items():
                        projected[name] = sanitized_source(
                            json.dumps(fields, ensure_ascii=False).encode(),
                            "json",
                            security_redactions=redactions,
                            resource_id="subresources/" + name,
                        )
                    resources.update(projected)
            for name, body in inputs.resources.items():
                kind = name.rsplit(".", 1)[-1]
                try:
                    resources[name] = sanitized_source(
                        body,
                        kind,
                        security_redactions=redactions,
                        resource_id="subresources/" + name,
                        html_content=(original, primary)
                        if policy and name == policy.snapshot_response
                        else None,
                    )
                except (ValueError, LookupError):
                    unavailable.append(name)
        except (ValueError, LookupError):
            info["replay_capabilities"] = {
                "body": False,
                "level": 0,
                "reason": "source_not_safely_replayable",
            }
            return cls(info, metadata, None, {})
        if redactions:
            info["security_redactions"] = redactions
            for key, ledger in inputs.sources.ledgers.items():
                refs = tuple(
                    SourceRef(
                        key,
                        entry["node_path"]
                        if "node_path" in entry
                        else f"line[{entry['line']}]",
                        "security_redaction",
                        entry["ordinal"],
                    )
                    for entry in redactions
                    if entry["resource_id"] == key
                    or entry["resource_id"] == "subresources/" + key
                )
                if refs:
                    inputs.sources.ledgers[key] = replace(
                        ledger, security_redactions=refs
                    )
        if unavailable:
            info["unavailable_resources"] = unavailable
        info["replay_capabilities"] = {"body": True, "level": 2 if resources else 1}
        if parameters.get("supplementary_pages"):
            info["replay_capabilities"]["supplementary"] = all(
                entry["name"] in resources
                for entry in parameters["supplementary_pages"]
            )
        return cls(info, metadata, primary, resources, projected_fields=projected)


def snapshot_status(
    bundle: SourceSnapshotBundle | None, *, supplementary_requested: bool
) -> SnapshotStatus:
    """Evaluate what can be independently replayed from the retained bytes."""
    if bundle is None or not bundle.primary:
        return "unavailable"
    capabilities = bundle.info.get("replay_capabilities", {})
    if capabilities.get("body") is False:
        return "unavailable"
    if bundle.info.get("unavailable_resources"):
        return "partial"
    if any(
        bundle.resources.get(name) != expected
        for name, expected in bundle.projected_fields.items()
    ):
        return "partial"
    params = bundle.info.get("parameters", {})
    from .providers._registry import optional_provider_bundle

    policy = optional_provider_bundle(bundle.info.get("provider"))
    required = (
        policy.required_resources(params, supplementary_requested)
        if policy and policy.required_resources
        else []
    )
    if supplementary_requested:
        if capabilities.get("supplementary") is False:
            return "partial"
        required.extend(p.get("name") for p in params.get("supplementary_pages", ()))
    if any(not bundle.resources.get(name) for name in required):
        return "partial"
    return "replayable"
