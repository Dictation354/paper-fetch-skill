"""Source observations before provider selection or mutation."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import urljoin, urlsplit
from xml.etree.ElementTree import Element

from bs4 import BeautifulSoup, NavigableString, Tag

from ..formula.validation import TexResponses, formula_validation_session, tex_responses
from ..models.segments import SourceRef as SourceRef
from ..redaction import ProseRedactor

if TYPE_CHECKING:
    from ..models.objects import ObjectRegistry
    from ..models.segments import Paragraph
    from .attachment_ledger import AttachmentEntry
    from .html.provider_rules import ProviderHtmlRules


def local_name(node: Tag | Element) -> str:
    if isinstance(node, Tag):
        return node.name
    return (
        node.tag.rsplit("}", 1)[-1].rsplit(":", 1)[-1]
        if isinstance(node.tag, str)
        else ""
    )


def _children(node: Tag | Element) -> Iterator[Tag | Element]:
    if isinstance(node, Tag):
        yield from (n for n in node.children if isinstance(n, Tag))
    else:
        yield from (c for c in node if isinstance(c.tag, str))


def child_elements(
    node: Tag | Element, path: str, *, marked: bool = False
) -> Iterator[tuple[str, Tag | Element]]:
    counts: Counter[str] = Counter()
    for child in _children(node):
        name = local_name(child)
        counts[name] += 1
        original = (
            child.get("data-paper-fetch-path")
            if marked and isinstance(child, Tag)
            else None
        )
        yield str(original or f"{path}/{name}[{counts[name]}]"), child


def walk_elements(root: Tag | Element) -> Iterator[tuple[str, Tag | Element]]:
    """Yield local-name XPath positions on the untouched tree, including its root."""
    pending = [
        ("" if local_name(root) == "[document]" else f"/{local_name(root)}[1]", root)
    ]
    while pending:
        path, node = pending.pop()
        if path:
            yield path, node
        pending.extend(reversed(list(child_elements(node, path))))


def mark_paths(root: Tag) -> None:
    """Bind and protect visible fields of the provider's editable copy."""
    for path, node in walk_elements(root):
        assert isinstance(node, Tag)
        node["data-paper-fetch-path"] = path
        # Only the provider can declare marks that carry a legend or indentation.
        if node.name in {"span", "p", "td"}:
            node.attrs.pop("data-paper-fetch-color", None)
            node.attrs.pop("data-paper-fetch-background-color", None)
            node.attrs.pop("data-paper-fetch-underline", None)
            node.attrs.pop("data-paper-fetch-indent", None)
        if node.name == "math":
            node.attrs.pop("data-paper-fetch-alttext-tex", None)
        if node.name == "img":
            node.attrs.pop("data-paper-fetch-formula-urls", None)
    protect = ProseRedactor()
    for child in root.descendants:
        if type(child) is NavigableString and (safe := protect(child)) != child:
            child.replace_with(safe)


def _protect_xml(node: Element, protect: ProseRedactor) -> None:
    """An element's tail follows its entire subtree in reading order."""
    if node.text:
        node.text = protect(node.text)
    for child in node:
        _protect_xml(child, protect)
        if child.tail:
            child.tail = protect(child.tail)


@dataclass(frozen=True, slots=True)
class Resource:
    resource_id: str
    kind: str
    body: bytes = field(repr=False)
    url: str = field(default="", repr=False)
    parent: SourceRef | None = None
    request_url: str = field(default="", repr=False)
    aliases: tuple[SourceRef, ...] = ()
    embedded: bool = False
    retain_instructions: bool = False

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.body).hexdigest()

    def parse(self) -> Any:
        if self.kind == "image":
            return self.body
        if self.kind == "xml":
            from ..xml_security import parse_xml

            return parse_xml(
                self.body,
                allow_external_doctype=True,
                retain_instructions=self.retain_instructions,
            )
        if self.kind == "json":
            return json.loads(self.body)
        if self.kind == "csv":
            # Physical input lines. The table reader alone interprets quoted CSV cells.
            return self.body.decode().splitlines(keepends=True)
        from .html.parsing import choose_parser, decode_html

        return BeautifulSoup(
            decode_html(self.body),
            choose_parser(),
            preserve_whitespace_tags={"pre", "textarea", "code", "monospace"},
        )


@dataclass(frozen=True, slots=True)
class Entry:
    source: SourceRef
    target: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class SourceLedger:
    resource_id: str
    sha256: str
    paths: tuple[str, ...]
    entries: tuple[Entry, ...]
    security_redactions: tuple[SourceRef, ...] = ()


@dataclass
class DocumentSources:
    """Runtime inputs for one article. Only verification summaries leave this scope."""

    xml_paths: dict[Element, str] = field(default_factory=dict, repr=False)
    xml_underlines: set[Element] = field(default_factory=set, repr=False)
    # Original positions backed by a retained projection of the page script.
    projected_script_paths: set[str] = field(default_factory=set, repr=False)
    formula_diagnostics: list[tuple[Literal["fallback", "missing"], str | None]] = (
        field(default_factory=list, repr=False)
    )
    tex_validations: TexResponses = field(default_factory=dict, repr=False)
    resources: dict[str, Resource] = field(default_factory=dict, repr=False)
    roots: dict[str, Any] = field(default_factory=dict, repr=False)
    ledgers: dict[str, SourceLedger] = field(default_factory=dict, repr=False)
    requests: dict[SourceRef, str] = field(default_factory=dict, repr=False)
    attachments: dict[str, tuple[AttachmentEntry, ...]] = field(
        default_factory=dict, repr=False
    )
    objects: list[dict[str, Any]] = field(default_factory=list, repr=False)
    registry: ObjectRegistry | None = field(default=None, repr=False)
    discovery_losses: list[tuple[str, str]] = field(default_factory=list)
    unresolved_references: list[SourceRef] = field(default_factory=list)
    unresolved_affiliations: list[SourceRef] = field(default_factory=list)
    unresolved_media: list[SourceRef] = field(default_factory=list)
    unresolved_blocks: list[SourceRef] = field(default_factory=list)
    route: str = ""
    xml_cross_ref_prefix: str = ""
    html_rules: ProviderHtmlRules | None = None
    html_equation: Callable[[Tag, str], Paragraph | None] | None = field(
        default=None, repr=False
    )
    resolver_metadata: dict[str, Any] = field(default_factory=dict, repr=False)

    def request(
        self, name: str, url: str, *, origin: str = "primary", path: str = ""
    ) -> SourceRef:
        """A provider request without an HTML control has its own acquisition origin.

        Keep the requested address separate from the response and any redirect.
        A field path, when supplied, names the original API field that triggered it.
        """
        source = SourceRef(origin, path or "@request/" + name, "request")
        self.requests[source] = url
        return source

    def remember_metadata(self, metadata: Mapping[str, Any]) -> None:
        """Detach only original resolver inputs used in the article field checks."""
        from copy import deepcopy

        self.resolver_metadata = {
            key: deepcopy(metadata[key])
            for key in (
                "title",
                "authors",
                "journal_title",
                "journal",
                "article_type",
                "publication_dates",
                "keywords",
                "license_urls",
                "relations",
                "update_to",
                "abstract",
                "doi",
                "landing_page_url",
            )
            if key in metadata
        }

    def add(self, resource: Resource, *, root: Any = None) -> SourceLedger:
        key = resource.resource_id
        if key in self.resources:
            raise ValueError("Duplicate source resource")
        if root is None:
            root = resource.parse()
        self.resources[key] = resource
        self.roots[key] = root
        if isinstance(root, Element):
            self.xml_paths.update(
                (e, p) for p, e in walk_elements(root) if isinstance(e, Element)
            )
        self.ledgers[key] = register(resource, root)
        return self.ledgers[key]

    @classmethod
    def xml(
        cls,
        raw: bytes,
        url: str,
        working: Element,
        *,
        original: Element | None = None,
        retain_instructions: bool = False,
    ) -> DocumentSources:
        """Keep source evidence apart from the publisher's mutable working tree."""
        from copy import deepcopy

        sources = cls()
        sources.add(
            Resource(
                "primary", "xml", raw, url, retain_instructions=retain_instructions
            ),
            root=deepcopy(working) if original is None else original,
        )
        sources.xml_paths.update(
            (e, p) for p, e in walk_elements(working) if isinstance(e, Element)
        )
        _protect_xml(working, ProseRedactor())
        return sources

    def attachment_entries(
        self, provider: str, resource_id: str = "primary"
    ) -> tuple[AttachmentEntry, ...]:
        """Freeze each resource's original controls before any download selection."""
        from .attachment_ledger import discover_attachments

        if resource_id not in self.attachments:
            self.attachments[resource_id] = discover_attachments(
                self.roots[resource_id],
                provider=provider,
                source_url=self.resources[resource_id].url,
                resource_id=resource_id,
            )
        return self.attachments[resource_id]

    def ordered_asset_rows(
        self, *, front_matter: str | None = None
    ) -> list[dict[str, Any]]:
        """Finalize source order when extraction hands the inventory to acquisition."""
        assert self.registry is not None
        # Attachments are discovered before parsing the body. Restore
        # original control order before any request chooses a subset.
        # Paths are local to each response. Front matter can precede the
        # body even when it comes from a separately registered landing page.
        order = {
            (key, path): (-1 if key == front_matter else page, i)
            for page, (key, ledger) in enumerate(self.ledgers.items())
            for i, path in enumerate(ledger.paths)
        }

        def position(obj):
            origin = obj.origins[0].source
            return order.get(
                (origin.resource_id, origin.node_path), (len(self.ledgers), 0)
            )

        objects = sorted(self.registry.objects.values(), key=position)
        self.registry.objects = {o.object_id: o for o in objects}
        for index, obj in enumerate(objects):
            obj.source_order = index
        return self.registry.asset_rows()

    @contextmanager
    def extract(
        self,
        provider: str,
        article_id: str,
        route: str,
    ) -> Iterator[ObjectRegistry]:
        """Scope nested provider callbacks to the same source inventory."""
        from ..models.objects import ObjectRegistry
        from ..providers._registry import optional_provider_bundle

        bundle = optional_provider_bundle(provider)
        if bundle:
            self.xml_cross_ref_prefix = bundle.xml_cross_ref_prefix
            self.html_equation = bundle.html_equation
            self.html_rules = bundle.html_rules
        primary = self.resources["primary"]
        if not article_id and primary.kind == "html":
            # Direct publisher URLs (e.g. a ScienceDirect PII) can have no
            # resolver DOI. Bind the page declaration before any object exists.
            from .html._metadata import extract_doi_from_meta, meta_key

            fields: dict[str, list[str]] = {}
            for tag in self.roots["primary"].select("head meta[content]"):
                fields.setdefault(meta_key(tag.attrs), []).append(str(tag["content"]))
            article_id = extract_doi_from_meta(fields) or primary.url
        for key in self.resources:
            self.attachment_entries(provider, key)
        self.route = route
        self.registry = ObjectRegistry(
            article_id or primary.url, provider, primary.url, primary.kind, True
        )
        token = current_sources.set(self)
        response_token = tex_responses.set(self.tex_validations)
        try:
            if primary.kind == "html" and not (
                bundle and bundle.owns_attachment_inventory
            ):
                from .html.assets.supplementary import attachment_assets

                self.registry.declare(
                    attachment_assets(self.attachments["primary"], primary.url)
                )
            # Every accepted document owns its macros. Nested HTML callbacks
            # share this scope until all selections and diagnostics are read.
            with formula_validation_session(new_document=True) as session:
                session.reconcile_mathml = bundle.reconcile_mathml if bundle else None
                session.native_mathml_latex = (
                    bundle.native_mathml_latex if bundle else None
                )
                yield self.registry
        finally:
            tex_responses.reset(response_token)
            current_sources.reset(token)


current_sources: ContextVar[DocumentSources | None] = ContextVar(
    "paper_sources", default=None
)


def primary_html(html_text: str) -> BeautifulSoup | None:
    """Read the original tree only for the exact captured HTML input."""
    sources = current_sources.get()
    if sources is None:
        return None
    root = sources.roots.get("primary")
    if (
        isinstance(root, BeautifulSoup)
        and sources.resources["primary"].body == html_text.encode()
    ):
        return root
    return None


def editable_html(html_text: str) -> BeautifulSoup:
    """Mark the working tree without changing the captured input or its positions."""
    from copy import deepcopy

    from .html.parsing import choose_parser

    original = primary_html(html_text)
    soup = (
        deepcopy(original)
        if original is not None
        else BeautifulSoup(
            html_text,
            choose_parser(),
            preserve_whitespace_tags={"pre", "textarea", "code", "monospace"},
        )
    )
    mark_paths(soup)
    return soup


def entry_targets(node: Tag | Element, url: str) -> Iterator[tuple[str, str]]:
    name = local_name(node)
    from .html.asset_fields import FULL_SIZE_IMAGE_ATTRS, PREVIEW_IMAGE_ATTRS

    attrs = node.attrs if isinstance(node, Tag) else node.attrib
    for key in (
        "href",
        "{http://www.w3.org/1999/xlink}href",
        "src",
        "data-src",
        "poster",
        "data",
        "srcset",
        "data-srcset",
        "data-supp-info-image",
        "xlink:href",
        "data-full-src",
        "data-original-image",
        "data-enlarged-image",
        *FULL_SIZE_IMAGE_ATTRS,
        *(k for k in PREVIEW_IMAGE_ATTRS if k not in {"src", "data-src"}),
    ):
        value = attrs.get(key)
        if not isinstance(value, str) or not value.strip():
            continue
        if key == "data" and name != "object":
            continue
        if name in ("script", "style", "link"):
            continue
        if key.endswith("srcset"):
            # One entry per rendition, not the entire descriptor list as a URL.
            for match in re.finditer(r"(?:^|,)\s*([^,\s]+)[^,]*", value):
                yield "media", urljoin(url, match[1])
            continue
        try:
            path = urlsplit(value).path.lower()
        except ValueError:
            yield "invalid_url", value
            continue
        if key == "poster":
            role = "poster"
        elif (
            key in FULL_SIZE_IMAGE_ATTRS
            or key
            in {
                "data-supp-info-image",
                "data-full-src",
                "data-original-image",
                "data-enlarged-image",
            }
            or name
            in (
                "img",
                "object",
                "video",
                "source",
                "graphic",
                "inline-graphic",
                "media",
                "audio",
            )
        ):
            role = "media"
        elif "/tables/" in path:
            role = "table_page"
        elif "/figures/" in path:
            role = "figure_page"
        elif (
            name in ("supplementary-material", "inline-supplementary-material")
            or "download" in attrs
            or path.endswith(
                (".csv", ".tsv", ".mp4", ".zip", ".xls", ".xlsx", ".docx", ".pptx")
            )
        ):
            role = "attachment"
        else:
            role = "link"
        yield role, urljoin(url, value)


def walk_fields(value: Any, path: str = "") -> Iterator[tuple[str, Any]]:
    """Yield the captured field or row and its JSON Pointer in source order."""
    yield path, value
    if isinstance(value, dict):
        for key, item in value.items():
            token = key.replace("~", "~0").replace("/", "~1")
            yield from walk_fields(item, f"{path}/{token}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from walk_fields(item, f"{path}/{index}")


def register(resource: Resource, root: Any = None) -> SourceLedger:
    """Keep source order and targets without assigning article roles or hashing text."""
    if root is None:
        root = resource.parse()
    paths: list[str] = []
    entries: list[Entry] = []
    if resource.kind == "image":
        paths.append("/image[1]")
    elif resource.kind in {"json", "csv"}:
        for path, data in walk_fields(root):
            paths.append(path)
            if (
                resource.kind == "json"
                and isinstance(data, str)
                and data.startswith(("https://", "http://", "/"))
            ):
                entries.append(
                    Entry(
                        SourceRef(resource.resource_id, path, "api"),
                        urljoin(resource.url, data),
                    )
                )
    else:
        for path, node in walk_elements(root):
            paths.append(path)
            for i, (kind, target) in enumerate(entry_targets(node, resource.url)):
                entries.append(
                    Entry(SourceRef(resource.resource_id, path, kind, i), target)
                )
    return SourceLedger(
        resource.resource_id, resource.sha256, tuple(paths), tuple(entries)
    )


@contextmanager
def html_document(
    provider: str,
    html_text: str,
    source_url: str,
    *,
    article_id: str = "",
    route: str = "browser_html",
) -> Iterator[DocumentSources]:
    """A direct parser invocation and a fetch share the same document lifetime."""
    sources = current_sources.get()
    if sources is not None:
        yield sources
        return
    sources = DocumentSources()
    sources.add(Resource("primary", "html", html_text.encode(), source_url))
    with sources.extract(provider, article_id, route):
        yield sources
