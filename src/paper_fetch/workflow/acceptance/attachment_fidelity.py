"""Check original material controls against registered objects before delivery."""

from __future__ import annotations

from collections.abc import Sequence

from ...extraction.attachment_ledger import (
    AttachmentCandidateLedger,
    AttachmentDisposition,
    AttachmentEntry,
)
from ...extraction.source_ledger import SourceRef
from ...models.objects import PaperObject
from .fidelity import Checks
from .source_coverage import security_edit_matches


def _targets(obj: PaperObject) -> set[str]:
    """Only original locators can establish which control acquired this object."""
    return {
        str(rep.source_locator[k])
        for rep in obj.representations
        for k in (
            "url",
            "source_href",
            "source_ref",
            "original_url",
            "source_url",
            "download_url",
        )
        if rep.source_locator.get(k)
    }


def check_attachments(
    checks: Checks,
    expected: Sequence[AttachmentEntry],
    *,
    registered: Sequence[PaperObject],
    requested: bool,
    discovery_complete: bool,
    discovery_status: str | None = None,
    available_indices: Sequence[str] = (),
) -> AttachmentCandidateLedger:
    """Consume each registered object once, with explicit exceptions for proved aliases."""
    dispositions: dict[SourceRef, AttachmentDisposition] = {}
    claimed: dict[SourceRef, tuple[int, tuple[str, ...]]] = {}
    locations = [
        {(o.source.resource_id, o.source.node_path) for o in obj.origins}
        for obj in registered
    ]
    candidates = [(obj.kind, _targets(obj)) for obj in registered]
    unmatched = set(range(len(candidates)))
    resolved = True
    # An inline reference can precede the official attachment control.
    for entry in sorted(expected, key=lambda item: item.equivalent_to is not None):
        ref = entry.source
        location = f"{ref.resource_id}:{ref.node_path}"
        target = ""
        if ref.role == "peer_review":
            state = "excluded_with_evidence"
        elif not entry.targets:
            state = "unsupported_media"
            checks.issue("source", "unsupported_media", location)
        elif ref.role == "index":
            found = not requested or any(
                url in available_indices for url in entry.targets
            )
            target = "index" if requested else "out_of_request_scope"
            state = "registered" if found else "unresolved_entry"
            checks.check("source", found, "source_entry_missing", location, target)
        else:
            if entry.equivalent_to:
                owner = claimed.get(entry.equivalent_to)
                match = (
                    owner[0]
                    if owner and set(owner[1]).intersection(entry.targets)
                    else None
                )
                state = "merged_duplicate"
            else:
                match = next(
                    (
                        i
                        for i, (kind, targets) in enumerate(candidates)
                        if i in unmatched
                        and kind == ref.role
                        and (ref.resource_id, ref.node_path) in locations[i]
                        and (
                            targets.intersection(entry.targets)
                            or any(
                                security_edit_matches(original, public)
                                for original in entry.targets
                                for public in targets
                            )
                        )
                    ),
                    None,
                )
                state = "registered"
            if match is None:
                state = "unresolved_entry"
            else:
                claimed[ref] = match, entry.targets
                unmatched.discard(match)
                target = registered[match].object_id
            checks.check(
                "source",
                match is not None,
                "source_entry_missing",
                location,
                target or "supplementary.assets",
            )
            checks.check(
                "objects",
                match is not None,
                "object_missing",
                location,
                target or "supplementary.assets",
            )
        if state in {"unresolved_entry", "unsupported_media"}:
            resolved = False
        dispositions[ref] = AttachmentDisposition(ref, state, entry.rule, target)
    for index in sorted(unmatched):
        checks.issue(
            "objects",
            "object_binding_unresolved",
            "attachments",
            registered[index].object_id,
        )
    identities = [obj.object_id for obj in registered]
    unique = len(set(identities)) == len(identities)
    has_material = any(e.source.role not in {"index", "peer_review"} for e in expected)
    if discovery_status in {"empty", "peer_review_only"}:
        resolved &= not has_material and not registered
        resolved &= (discovery_status == "peer_review_only") == any(
            e.source.role == "peer_review" for e in expected
        )
    complete = (
        discovery_complete
        and resolved
        and unique
        and not unmatched
        and discovery_status != "incomplete"
    )
    checks.check(
        "source", resolved, "source_unclaimed", "attachments", "supplementary.assets"
    )
    checks.check(
        "objects",
        unique,
        "object_binding_unresolved",
        "attachments",
        "supplementary.assets",
    )
    if requested:
        checks.check(
            "projection",
            complete,
            "discovery_incomplete",
            "attachments",
            "supplementary.discovery_status",
        )
    return AttachmentCandidateLedger(
        tuple(dispositions[e.source] for e in expected), complete
    )
