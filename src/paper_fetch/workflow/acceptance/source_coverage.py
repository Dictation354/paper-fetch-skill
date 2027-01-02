"""Bind captured resource edges and verify security edits for requested snapshots."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import replace
from itertools import zip_longest
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote, urldefrag

from bs4 import Comment, Tag

from ...extraction.source_ledger import (
    DocumentSources,
    Resource,
    SourceRef,
    walk_elements,
    walk_fields,
)
from ...redaction import is_ccdc_deposition_query
from .fidelity import Checks

if TYPE_CHECKING:
    from ...models.schema import ArticleModel, FetchEnvelope
    from ...providers.base import ProviderContent
    from ...source_snapshot import SourceSnapshotBundle


def check_resources(
    checks: Checks,
    sources: DocumentSources,
) -> dict[SourceRef, Resource]:
    """Follow actual request edges, in capture order, including all shared controls."""
    resources = sources.resources
    checks.check(
        "source",
        list(resources)[:1] == ["primary"]
        and list(resources) == list(sources.ledgers) == list(sources.roots),
        "source_region_missing",
        "primary",
        "sources.ledgers",
    )
    targets: dict[SourceRef, tuple[str, ...]] = {
        entry.source: (entry.target,)
        for ledger in sources.ledgers.values()
        for entry in ledger.entries
    }
    # A nested index is an attachment control, not the ordinary in-text link
    # that might be present at the same DOM coordinate.
    targets.update(
        (entry.source, entry.targets)
        for entries in sources.attachments.values()
        for entry in entries
        if entry.source.role == "index"
    )
    for ref, address in sources.requests.items():
        targets[ref] = (address,)
        if not ref.node_path.startswith("@request/"):
            origin = sources.ledgers.get(ref.resource_id)
            checks.check(
                "source",
                bool(origin and ref.node_path in origin.paths),
                "source_entry_missing",
                ref.resource_id + ref.node_path,
                "ledger.paths",
            )
    reached: set[str] = set()
    received: dict[SourceRef, Resource] = {}
    for key, res in resources.items():
        ledger = sources.ledgers.get(key)
        if ledger is None or key not in sources.roots or key != res.resource_id:
            checks.issue("source", "source_region_missing", key, "sources.ledgers")
            continue
        checks.check(
            "source",
            ledger.sha256 == res.sha256,
            "source_region_missing",
            key,
            "digest",
        )
        if res.parent is None:
            checks.check(
                "source",
                key == "primary" and not res.aliases,
                "source_entry_missing",
                key,
                "resource.parent",
            )
        else:
            for ref in (res.parent, *res.aliases):
                requested = urldefrag(res.request_url or res.url).url
                valid = (
                    ref.resource_id in reached
                    and ref not in received
                    and bool(requested and res.body)
                    and any(
                        urldefrag(url).url == requested for url in targets.get(ref, ())
                    )
                )
                checks.check(
                    "source",
                    valid,
                    "source_entry_missing",
                    ref.resource_id + ref.node_path,
                    key,
                )
                if valid:
                    received[ref] = res
        reached.add(key)
    for ref in sources.requests:
        checks.check(
            "source",
            ref in received,
            "source_entry_missing",
            ref.resource_id + ref.node_path,
            "sources.resources",
        )
    return received


_PRIVATE_NAME = re.compile(
    r"(?i)(?:j?session(?:-?id)?|sid|(?:access|refresh|auth|id|csrf|xsrf)?-?token|"
    r"(?:api|access)-?key|awsaccesskeyid|key|auth|authorization|passw(?:or)?d|signature|sig|policy|"
    r"key-pair-id|x-(?:amz|goog)-[a-z0-9-]+|credential|jwt|secret|cookie|csrf|xsrf|view-only|t:state:client)"
)
_MATRIX = re.compile(r"""(?<!&amp);([^;/?#=\s<>"']+)=([^;/?#\s<>"']*)""")
_QUERY = re.compile(r"""[?#][^\s"'<>#)]+""")
_VIDEO = re.compile(r"(//videodelivery\.net/)eyJ[\w-]+\.[\w-]+\.[\w-]+(?=/)")
_PASSWORD = re.compile(
    r"(?i)(\bpassword\s*:\s*)([^\s,;<>]+?)(?=[.?!]?(?:[,;<>]|$)|[.?!]\s)"
)
_UNBOUNDED = re.compile(
    r"(?i)\bbearer\s+(?!of\s+\w)\S+|\b(?:(?:api|signing|access)[_-]?key|"
    r"session[_-]?id|storage[_-]?state|(?:access|csrf|auth|refresh)[_-]?token|"
    r"authorization|set-cookie|cookie|x-amz-signature|view_only)\s*[:=]|"
    r"\bpassword\s*:(?!\s*\[REDACTED\])"
)
_ACCESS_LABEL = re.compile(
    r"(?i)\b(?:password\s*:|(?:authorization\s*:\s*)?bearer)\s*$"
)


def _private(name: str) -> bool:
    return bool(_PRIVATE_NAME.fullmatch(unquote(name).replace("_", "-")))


def _query(match: re.Match[str]) -> str:
    if is_ccdc_deposition_query(match):
        return match[0]
    retained = ""
    delimiter = match[0][0]
    pieces = re.split("(&(?:amp;)?)", match[0][1:])
    error_code = any(unquote(p) == "error=cookies_not_supported" for p in pieces)
    for piece in pieces:
        if piece in ("&", "&amp;"):
            if retained:
                delimiter = piece
            continue
        key, sep, _ = piece.partition("=")
        if not (sep and (_private(key) or (error_code and unquote(key) == "code"))):
            retained += delimiter + piece
    return retained


def has_private_text(text: str) -> bool:
    """Reject remaining credentials without rewriting a frozen scientific field."""
    # The Markdown escape appears twice in serialized BOTH output.
    if "REDACTED" in text:
        text = text.replace(r"\\[REDACTED\\]", "[REDACTED]").replace(
            r"\[REDACTED\]", "[REDACTED]"
        )
        text = re.sub(
            r"(?i)\b(?:password\s*:|(?:authorization\s*:\s*)?bearer)"
            r"(?:\*{1,3})?\s*(?:\*{1,3})?\[REDACTED\]",
            "",
            text,
        )
    if _ACCESS_LABEL.fullmatch(text.strip()):
        return False
    if _UNBOUNDED.search(text) or _VIDEO.search(text):
        return True
    if re.search(r"""(?i)https?://[^/?#\s<>"']+@""", text):
        return True
    if "=" not in text:
        return False
    return any(_private(m[1]) for m in _MATRIX.finditer(text)) or any(
        "=" in m[0] and _query(m) != m[0] for m in _QUERY.finditer(text)
    )


def public_field(original: str, *, presentation: bool = True) -> str:
    """Apply the independently bounded edits to one original metadata field."""
    expected = _VIDEO.sub(r"\1[redacted]", original)
    expected = re.sub(r"""(?i)((?:https?:)?//)[^/?#\s<>"']*@""", r"\1", expected)
    expected = _MATRIX.sub(lambda m: "" if _private(m[1]) else m[0], expected)
    expected = _QUERY.sub(_query, expected)
    expected = _PASSWORD.sub(r"\1[REDACTED]", expected)
    if presentation:
        # The snapshot validator must still refuse an authorization value.
        expected = re.sub(
            r"(?i)(\bbearer\s+)(?!of\s+\w)[a-z0-9._~+/-]+?=*(?=[.?!]?(?:[\s,;]|$))",
            r"\1[REDACTED]",
            expected,
        )
    return expected


def security_edit_matches(
    original: str, saved: str, *, presentation: bool = False
) -> bool:
    """Prove retained characters and field boundaries against the original field."""
    expected = public_field(original, presentation=presentation)
    if presentation:
        return expected == saved and not has_private_text(saved)
    return expected == saved and (
        saved.strip().casefold() == "password:" or not _UNBOUNDED.search(saved)
    )


def check_security_edits(
    checks: Checks, original: str, saved: str, *, location: str
) -> None:
    """Only bounded, local security edits are permitted in a scientific field."""
    checks.check(
        "projection",
        security_edit_matches(original, saved),
        "snapshot_redaction_mismatch",
        location,
        "snapshot/" + location,
    )


def _html_slots(node: Tag, path: str) -> Iterator[tuple[str, str]]:
    # A text run before a subscript must not be silently moved after it.
    # Removed controls do not introduce a boundary in the scientific text.
    position = 0
    text = ""
    for child in node.contents:
        if isinstance(child, str):
            if not isinstance(child, Comment):
                text += child
            continue
        if not isinstance(child, Tag) or child.name in {"input", "meta", "style"}:
            continue
        if child.name == "script":
            kind = str(child.get("type", "")).lower()
            if not kind.startswith(("math/tex", "application/mathml+xml")):
                continue
            yield f"{path}/math[{position}]", child.get_text()
        if text.strip() or "/pre[" in path or "/code[" in path:
            yield f"{path}/text[{position}]", text
        position += 1
        # A bold password prompt immediately followed by an ordinary text
        # field governs that field alone. Its own position is checked below.
        text = (
            "Password:"
            if child.name in {"b", "bold", "strong"}
            and child.get_text(strip=True).casefold() == "password:"
            and isinstance(child.next_sibling, str)
            else ""
        )
    yield (
        f"{path}/text[{position}]",
        text if text.strip() or "/pre[" in path or "/code[" in path else "",
    )


def _snapshot_fields(root: Any, kind: str) -> Iterator[tuple[str, str]]:
    """Compare literal scientific fields. Ignore scripts and navigation controls."""
    for path, node in walk_elements(root):
        tag = node.name if isinstance(node, Tag) else node.tag.rsplit("}", 1)[-1]
        if kind == "html" and (
            tag in {"script", "style", "input", "meta"}
            or not any(
                k in path
                for k in (
                    "/article[",
                    "/p[",
                    "/pre[",
                    "/code[",
                    "/figure[",
                    "/table[",
                    "/math[",
                )
            )
        ):
            continue
        if kind == "html":
            yield from _html_slots(node, path)
        else:
            value = node.text or ""
            yield (
                path,
                value if value.strip() or "/pre[" in path or "/code[" in path else "",
            )
            if node.tail:
                prompt = (
                    "Password:"
                    if tag in {"b", "bold", "strong"}
                    and value.strip().casefold() == "password:"
                    else ""
                )
                yield path + "/tail", prompt + node.tail
        for name in (
            "href",
            "{http://www.w3.org/1999/xlink}href",
            "src",
            "data-src",
            "srcset",
            "alt",
            "alttext",
            "id",
            "rid",
            "refid",
            "rowspan",
            "colspan",
            "headers",
            "scope",
            "colname",
            "namest",
            "nameend",
            "morerows",
            "spanname",
        ):
            raw = node.get(name)
            if isinstance(raw, list):
                raw = " ".join(raw)
            if isinstance(raw, str) and not raw.lstrip().lower().startswith(
                "javascript:"
            ):
                yield path + "/@" + name, raw


def _json_edits(checks, key, original, saved, recorded, ledger, html_content=None):
    """Check retained members, including each array position and private-field omission."""
    actual = dict(walk_fields(saved))
    changed = []
    hidden: set[str] = set()
    absent = object()
    for path, value in walk_fields(original):
        parent, _, field = path.rpartition("/")
        if parent and parent in hidden:
            hidden.add(path)
            continue
        if (_private(field) and field.casefold() != "key") or field.casefold() in {
            "account",
            "user",
            "username",
            "useremail",
            "userid",
            "userinfo",
            "currentuser",
            "storage_state",
            "browser_context_seed",
        }:
            hidden.add(path)
            changed.append(path)
            continue
        retained = actual.pop(path, absent)
        if isinstance(value, str) and isinstance(retained, str):
            if html_content is not None and path == "/htmlContent":
                checks.check(
                    "projection",
                    (value.encode(), retained.encode()) == html_content,
                    "snapshot_redaction_mismatch",
                    key + ":" + path,
                    "snapshot/" + key + ":" + path,
                )
            else:
                check_security_edits(checks, value, retained, location=key + ":" + path)
            if value != retained:
                changed.append(path)
        else:
            checks.check(
                "projection",
                type(value) is type(retained)
                and (isinstance(value, (dict, list)) or value == retained),
                "snapshot_redaction_mismatch",
                key + ":" + path,
                "snapshot/" + key + ":" + path,
            )
    checks.check(
        "projection", not actual, "snapshot_redaction_mismatch", key, "snapshot/" + key
    )
    expected = [
        dict(resource_id=key, role="security_redaction", node_path=path, ordinal=i)
        for i, path in enumerate(changed)
    ]
    checks.check(
        "projection",
        expected == recorded
        and (
            not ledger
            or [ref.node_path for ref in ledger.security_redactions] == changed
        ),
        "snapshot_redaction_mismatch",
        key,
        "security_redactions",
    )


def bind_snapshot(
    content: ProviderContent,
    bundle: SourceSnapshotBundle,
    *,
    target: ArticleModel | FetchEnvelope,
    evidence: dict[str, Any] | None,
) -> None:
    if evidence:
        checks = audit_snapshot(content, bundle)
        if bundle.primary and (
            (
                bundle.info.get("provider"),
                bundle.info.get("route_name"),
                bundle.info.get("representation"),
            )
            != (
                evidence.get("provider"),
                evidence.get("route"),
                evidence.get("representation"),
            )
            or bundle.info.get("route_name") != content.route_name
        ):
            checks.issue(
                "source", "fidelity_evidence_incompatible", "primary", "snapshot/route"
            )
        checks.append_to(evidence)
        if "snapshot_redaction_mismatch" in checks.codes("projection"):
            return
    target.__dict__["_source_snapshot"] = bundle
    target.__dict__["_snapshot_digest"] = bundle.digest()


def audit_snapshot(content: ProviderContent, bundle: SourceSnapshotBundle) -> Checks:
    """Check preserved article fields against the original source, before publication."""
    checks = Checks()
    if not bundle.primary:
        checks.issue(
            "projection",
            "requested_snapshot_unavailable",
            "primary",
            "snapshot/primary",
        )
        return checks
    from ...providers._registry import optional_provider_bundle

    policy = optional_provider_bundle(bundle.info.get("provider"))
    inputs = content.source_inputs
    originals = {
        "primary": inputs.primary
        if inputs and inputs.primary is not None
        else content.body
    }
    if inputs:
        originals.update(
            {"subresources/" + key: raw for key, raw in inputs.resources.items()}
        )
    for name, expected in bundle.projected_fields.items():
        key = "subresources/" + name
        saved = bundle.resources.get(name)
        checks.check(
            "projection",
            saved == expected,
            "snapshot_redaction_mismatch"
            if saved
            else "requested_snapshot_unavailable",
            key,
            "snapshot/" + key,
        )
    for key, original in originals.items():
        is_primary = key == "primary"
        kind = bundle.info["representation"] if is_primary else key.rsplit(".", 1)[-1]
        if kind == "image":
            checks.check(
                "projection",
                bundle.resources.get(key.split("/", 1)[1]) == original,
                "snapshot_redaction_mismatch",
                key,
                "snapshot/" + key,
            )
            continue
        if kind not in {"html", "xml", "json"}:
            continue
        saved = (
            bundle.primary if is_primary else bundle.resources.get(key.split("/", 1)[1])
        )
        if not saved:
            checks.issue(
                "projection", "requested_snapshot_unavailable", key, "snapshot/" + key
            )
            continue
        sources = inputs.sources if inputs else None
        origin = (
            key
            if sources and key in sources.resources
            else key.removeprefix("subresources/")
        )
        resource = sources.resources.get(origin) if sources else None
        ledger = sources.ledgers.get(origin) if sources else None
        try:
            if (
                sources
                and resource
                and resource.kind == kind
                and resource.body == original
            ):
                root = sources.roots[origin]
            else:
                resource = Resource(key, kind, original)
                root = resource.parse()
            # Identical bytes still receive the same security checks.
            after = root if saved == original else replace(resource, body=saved).parse()
        except ValueError:
            checks.issue(
                "projection", "snapshot_redaction_mismatch", key, "snapshot/" + key
            )
            continue
        recorded = [
            row
            for row in bundle.info.get("security_redactions", ())
            if row.get("resource_id") == key
        ]
        if kind == "json":
            html_content = None
            if (
                policy
                and policy.snapshot_response
                and key == "subresources/" + policy.snapshot_response
            ):
                html_content = originals["primary"], bundle.primary
            _json_edits(checks, key, root, after, recorded, ledger, html_content)
            continue
        if kind == "html" and isinstance(after, Tag):
            checks.check(
                "projection",
                after.find(attrs={"data-videoaccess": True}) is None,
                "snapshot_redaction_mismatch",
                key,
                "data-videoaccess",
            )
            checks.check(
                "projection",
                not any(
                    str(link["href"]).lstrip().casefold().startswith("javascript:")
                    for link in after.find_all(href=True)
                ),
                "snapshot_redaction_mismatch",
                key,
                "href",
            )
        changed = False
        for before, retained in zip_longest(
            _snapshot_fields(root, kind), _snapshot_fields(after, kind)
        ):
            if before is None or retained is None or before[0] != retained[0]:
                checks.issue(
                    "projection", "snapshot_redaction_mismatch", key, "snapshot"
                )
                break
            location, value = before
            check_security_edits(
                checks, value, retained[1], location=key + ":" + location
            )
            changed |= value != retained[1]
        if changed or recorded or ledger and ledger.security_redactions:
            checks.check(
                "projection",
                bool(recorded)
                and all(
                    row.get("role") == "security_redaction"
                    and row.get("ordinal") == ordinal
                    and isinstance(row.get("line"), int)
                    and row["line"] > 0
                    for ordinal, row in enumerate(recorded)
                )
                and (
                    not ledger
                    or [r.node_path for r in ledger.security_redactions]
                    == [f"line[{row['line']}]" for row in recorded]
                ),
                "snapshot_redaction_mismatch",
                key,
                "security_redactions",
            )
    return checks
