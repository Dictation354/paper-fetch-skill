"""Taylor & Francis tables."""

from __future__ import annotations

import csv
import io
import re
import threading
import time
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from ..extraction.html.parsing import choose_parser
from ..extraction.rich_text import read_blocks, read_inline, source_ref
from ..extraction.source_ledger import (
    Resource,
    current_sources,
    mark_paths,
    walk_elements,
)
from ..extraction.source_objects import read_table_fields
from ..models.objects import ObjectOrigin
from ..models.segments import Segment
from ..utils import normalize_text
from ._script_json import extract_assignment_json
from .browser_runtime.navigation import navigator_for, recover_get_result

if TYPE_CHECKING:
    from ..source_snapshot import SourceInputs

_TANDF_TABLE_DOWNLOAD_SELECTOR = (
    '.tableDownloadOption[id$="-table-wrapper"] '
    'a[href*="/action/downloadTable"][href*="downloadType=CSV"]'
)
_TANDF_TABLE_BATCH_SIZE = 24
_CSV_LIMIT_LOCK = threading.Lock()
_TANDF_TABLE_FETCH_MS = 2_000
_TANDF_TABLE_FETCH_CONCURRENCY = 4
_TANDF_READ_EMBEDDED_TABLES_SCRIPT = r"""
({ start, batchSize }) => {
  const source = window.tandf && window.tandf.tfviewerdata;
  const entries = source && Array.isArray(source.tables) ? source.tables : [];
  const tables = [];
  entries.slice(start, start + batchSize).forEach((entry) => {
    const tableId = entry && typeof entry.id === "string" ? entry.id : "";
    const content = entry && typeof entry.content === "string" ? entry.content : "";
    if (!/^[A-Za-z0-9_-]+$/.test(tableId) || !content) {
      return;
    }
    const documentFragment = new DOMParser().parseFromString(content, "text/html");
    const table = documentFragment.querySelector("table");
    if (!table) {
      return;
    }
    table.querySelectorAll(".ref-lnk .off-screen").forEach((label) => label.remove());
    const rows = Array.from(table.querySelectorAll("tr"))
      .map((row) => Array.from(row.querySelectorAll(":scope > th, :scope > td"))
        .map((cell) => (cell.textContent || "").replace(/\s+/g, " ").trim()))
      .filter((row) => row.some(Boolean));
    if (!rows.length) {
      return;
    }
    const caption = table.querySelector("caption");
    tables.push({
      tableId,
      caption: caption ? (caption.textContent || "").replace(/\s+/g, " ").trim() : "",
      rows,
    });
  });
  return {
    total: entries.length,
    tables,
  };
}
"""
_TANDF_FETCH_TABLE_CSV_BATCH_SCRIPT = """
async ({ entries, perTableTimeoutMs, totalTimeoutMs, concurrency }) => {
  const startedAt = performance.now();
  const deadline = startedAt + Math.max(1, totalTimeoutMs);
  const results = new Array(entries.length);
  let cursor = 0;

  const fetchOne = async (entry, index) => {
    let targetUrl;
    try {
      targetUrl = new URL(entry.href, window.location.href);
    } catch (error) {
      return { index, tableId: entry.tableId, ok: false, error: "invalid_url" };
    }
    if (targetUrl.origin !== window.location.origin) {
      return { index, tableId: entry.tableId, ok: false, error: "cross_origin" };
    }
    const remainingMs = Math.floor(deadline - performance.now());
    if (remainingMs <= 0) {
      return { index, tableId: entry.tableId, ok: false, error: "total_timeout" };
    }
    const timeoutMs = Math.max(1, Math.min(perTableTimeoutMs, remainingMs));
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
      const response = await fetch(targetUrl.href, {
        credentials: "same-origin",
        headers: { Accept: "text/csv" },
        signal: controller.signal,
      });
      const controls = document.getElementById(`${entry.tableId}-table-wrapper`);
      const target = controls ? controls.closest(".tableView") : null;
      const caption = target ? target.querySelector(".captionText") : null;
      return {
        index,
        tableId: entry.tableId,
        ok: response.ok,
        status: response.status,
        contentType: response.headers.get("content-type") || "",
        headers: {'cf-mitigated': response.headers.get('cf-mitigated') || ''},
        text: await response.text(),
        caption: caption ? (() => {
          const copy = caption.cloneNode(true);
          copy.querySelectorAll(".ref-lnk .off-screen").forEach((label) => label.remove());
          return copy.textContent || "";
        })() : "",
      };
    } catch (error) {
      return {
        index,
        tableId: entry.tableId,
        ok: false,
        status: 0,
        error: error && error.name ? error.name : "fetch_failed",
      };
    } finally {
      clearTimeout(timer);
    }
  };

  const worker = async () => {
    while (true) {
      const index = cursor++;
      if (index >= entries.length) {
        return;
      }
      results[index] = await fetchOne(entries[index], index);
    }
  };
  const workerCount = Math.min(Math.max(1, concurrency), entries.length || 1);
  await Promise.all(Array.from({ length: workerCount }, () => worker()));
  return {
    results,
    timedOut: performance.now() >= deadline,
    concurrency: workerCount,
  };
}
"""
_TANDF_INJECT_TABLE_SCRIPT = """
({ tableId, caption, rows }) => {
  const controls = document.getElementById(`${tableId}-table-wrapper`);
  const target = controls ? controls.closest(".tableView") : null;
  if (!target || !Array.isArray(rows) || rows.length === 0) {
    return false;
  }
  const existing = target.querySelector(
    `table[data-paper-fetch-hydrated-table="${tableId}"]`
  );
  if (existing) {
    return true;
  }
  const table = document.createElement("table");
  table.className = "topbot";
  table.setAttribute("data-paper-fetch-hydrated-table", tableId);
  if (caption) {
    const captionNode = document.createElement("caption");
    captionNode.textContent = caption;
    table.appendChild(captionNode);
  }
  const thead = document.createElement("thead");
  const tbody = document.createElement("tbody");
  rows.forEach((row, rowIndex) => {
    const tr = document.createElement("tr");
    row.forEach((value) => {
      const cell = document.createElement(rowIndex === 0 ? "th" : "td");
      cell.textContent = value == null ? "" : String(value);
      tr.appendChild(cell);
    });
    (rowIndex === 0 ? thead : tbody).appendChild(tr);
  });
  table.appendChild(thead);
  table.appendChild(tbody);
  target.appendChild(table);
  return true;
}
"""


def _tandf_viewer_payload(root: Tag) -> dict[str, list[tuple[str, str]]]:
    """Read the paired identifiers and fragments once for both viewers."""
    for script in root.find_all("script"):
        script_text = script.string if script.string is not None else script.get_text()
        if "tandf.tfviewerdata" not in script_text:
            continue
        candidate = extract_assignment_json(script_text, "tandf.tfviewerdata")
        if isinstance(candidate, Mapping):
            break
    else:
        return {}

    result: dict[str, list[tuple[str, str]]] = {}
    for key in ("tables", "figures"):
        entries = candidate.get(key)
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, Mapping):
                continue
            object_id, content = entry.get("id"), entry.get("content")
            if (
                isinstance(object_id, str)
                and re.fullmatch(r"[A-Za-z0-9_-]+", object_id)
                and isinstance(content, str)
            ):
                result.setdefault(key, []).append((object_id, content))
    return result


def public_article_fields(root: Tag, source_url: str) -> dict[str, Any]:
    """Keep only the fragments used for table structure and figure originals."""
    from ..source_snapshot import sanitized_source

    result = {
        key: [
            {
                "id": object_id,
                "content": sanitized_source(content.encode(), "html").decode(),
            }
            for object_id, content in entries
        ]
        for key, entries in _tandf_viewer_payload(root).items()
    }
    return {"viewer.json": result} if result else {}


def register_table_csv(inputs: SourceInputs) -> None:
    """Locate each captured CSV on the primary DOM before reading the table."""
    captures = inputs.parameters.get("table_csv")
    if not captures:
        return
    sources = inputs.sources
    root = sources.roots["primary"]
    entries = {
        e.source.node_path: e
        for e in sources.ledgers["primary"].entries
        if "/action/downloadTable" in e.target
    }
    for path, node in walk_elements(root):
        if path not in entries or not isinstance(node, Tag):
            continue
        control = node.get("id") or (node.parent and node.parent.get("id"))
        identity = str(control or "").removesuffix("-table-wrapper")
        name = captures.get(identity)
        if name and name in inputs.resources:
            entry = entries[path]
            inputs.add_resource(
                name,
                inputs.resources[name],
                entry.target,
                "csv",
                parent=entry.source,
            )


def replay_article_html(inputs: SourceInputs, html: str) -> str:
    if viewer := inputs.resources.get("viewer.json"):
        page = inputs.sources.resources["primary"]
        inputs.add_resource("viewer.json", viewer, page.url, "json")
    return replay_table_inputs(
        html, inputs.parameters.get("table_csv", {}), inputs.resources
    )


def replay_table_inputs(
    html: str, table_csv: Mapping[str, str], resources: Mapping[str, bytes]
) -> str:
    """Rebuild the browser row matrix before restoring richer publisher fragments."""
    if table_csv:
        doc = BeautifulSoup(html, choose_parser())
        for table in doc.select("table[data-paper-fetch-hydrated-table]"):
            name = table_csv.get(str(table["data-paper-fetch-hydrated-table"]))
            if not name:
                continue
            rows = _tandf_csv_rows(
                dict(ok=True, contentType="text/csv", text=resources[name].decode())
            )
            for part in table.find_all(["thead", "tbody"], recursive=False):
                part.decompose()
            head, body = doc.new_tag("thead"), doc.new_tag("tbody")
            for index, row in enumerate(rows):
                tr = doc.new_tag("tr")
                for value in row:
                    cell = doc.new_tag("td" if index else "th")
                    cell.string = value
                    tr.append(cell)
                (body if index else head).append(tr)
            table.extend([head, body])
        html = str(doc)
    if viewer := resources.get("viewer.json"):
        # Inert input for the same DOM reader used by online extraction.
        data = viewer.decode().replace("<", r"\u003c")
        html += f'<script type="application/json">tandf.tfviewerdata={data};</script>'
    return html


def viewer_fragment(
    kind: str, identity: str, content: str, control: Tag | None
) -> BeautifulSoup:
    """Register the viewer response before touching its rich cells or images."""
    fragment = BeautifulSoup(content, choose_parser())
    inputs = current_sources.get()
    if inputs is not None and control and control.get("data-paper-fetch-path"):
        resource_id = f"subresources/{kind}-{identity}.html"
        if resource_id not in inputs.resources:
            parent = source_ref(control, "link") if control.get("href") else None
            page = inputs.resources["primary"].url
            resource = Resource(
                resource_id,
                "html",
                content.encode(),
                page,
                parent=parent,
                request_url=urljoin(page, str(control.get("href") or "")),
                embedded=True,
            )
            inputs.add(resource)
            inputs.attachment_entries("tandf", resource_id)
        mark_paths(fragment)
        fragment["data-paper-fetch-resource"] = resource_id
    return fragment


def _table_viewer_link(controls: Tag) -> Tag | None:
    """Bind the popup to its own table, excluding in-text reference buttons."""
    identity = str(controls["id"]).removesuffix("-table-wrapper")
    return controls.find(
        "a",
        attrs={"data-popup-event-type": "table", "data-id": identity},
        recursive=False,
    )


def _hydrate_tandf_embedded_tables(
    selected: Tag, entries: list[tuple[str, str]]
) -> int:
    """Use the publisher's native grids instead of browser-injected CSV previews."""
    hydrated = 0
    for table_id, content in entries:
        controls = selected.find(
            id=f"{table_id}-table-wrapper", class_="tableDownloadOption"
        )
        if not controls or not (trigger := _table_viewer_link(controls)):
            continue
        owner = controls.find_parent(class_="tableView")
        if not owner:
            continue
        existing = owner.find("table")
        if existing and existing.get("data-paper-fetch-hydrated-table") != table_id:
            continue
        fragment = viewer_fragment("table", table_id, content, trigger)
        if not fragment.find(["td", "th"]):
            continue
        if existing:
            existing.decompose()
        for old in owner.select("[data-paper-fetch-hydrated-table-footnotes]"):
            if old.get("data-paper-fetch-hydrated-table-footnotes") == table_id:
                old.decompose()
        for grid in fragment.find_all("table"):
            if grid.find_parent("table"):
                continue
            grid["data-paper-fetch-hydrated-table"] = table_id
            owner.append(grid.extract())
        for note in fragment.select(".NLM_table-wrap-foot"):
            owner.append(note.extract())
        if resource := fragment.get("data-paper-fetch-resource"):
            owner["data-paper-fetch-resource"] = resource
        hydrated += 1
    return hydrated


def _title_key(node: Tag) -> tuple:
    return normalize_text(node.get_text(" ", strip=True)), tuple(
        (
            n.name,
            n.get("data-rid") or n.get("href") or n.get("src"),
            normalize_text(n.get_text(" ", strip=True)),
        )
        for n in node.select("sup,sub,em,i,b,strong,math,a,img,button")
    )


def prepare_tables(root: Tag, source_url: str) -> None:
    """Keep title and notes with the table whose controls opened the native view."""
    inputs = current_sources.get()
    assert inputs is not None
    for owner in root.select(".tableView"):
        definition = source_ref(owner, "definition")
        control = owner.select_one(".tableDownloadOption[id]")
        identity = str(control["id"]) if control else str(owner.get("id") or "")
        key = "#" + identity if identity else definition.node_path
        resource = str(owner.get("data-paper-fetch-resource") or "primary")
        grids = [
            table for table in owner.select("table") if not table.find_parent("table")
        ]
        if not grids:
            continue
        owner["data-paper-fetch-nonprose"] = "1"
        origins = [ObjectOrigin(definition, "body", None, "definition")]
        targets = [identity] if identity else []
        if control and (trigger := _table_viewer_link(control)):
            targets.append(str(trigger["data-id"]))
            origins.append(
                ObjectOrigin(
                    source_ref(trigger, "viewer_entry"), "body", None, "viewer_entry"
                )
            )
        row: dict[str, Any] = {
            "anchor_key": key,
            "kind": "table",
            "origins": tuple(origins),
            "reference_targets": targets,
        }
        title = owner.select_one(
            ":scope > .tableCaption .captionText"
        ) or owner.select_one(":scope > .tableCaption > p.fulltext")
        unique: list[Segment] = []
        for grid in grids:
            if caption := grid.find("caption", recursive=False):
                own = caption.select_one(".captionText") or caption
                if title is None:
                    title = own
                    own.extract()
                elif _title_key(title) == _title_key(own):
                    own.decompose()
                if caption.parent and caption.get_text(strip=True):
                    unique.extend(
                        read_blocks(
                            caption,
                            source_ref(caption, "caption", resource),
                            source_url=source_url,
                        )
                    )
        if title:
            title_resource = "primary" if title.parent else resource
            if marker := title.select_one(".captionLabel"):
                row["heading"] = normalize_text(marker.get_text(" ", strip=True))
                marker.decompose()
            row["rich_title"] = read_inline(
                title,
                source_ref(title, "table_title", title_resource),
                source_url=source_url,
            )
        row["rich_caption"] = tuple(unique)
        row["notes"] = tuple(
            block
            for note in owner.select(".NLM_table-wrap-foot")
            for block in read_blocks(
                note, source_ref(note, "table_note", resource), source_url=source_url
            )
        )
        read_table_fields(
            owner, source_ref(owner, "definition", resource), source_url, row=row
        )
        inputs.objects.append(row)
        owner["data-paper-fetch-object-key"] = key


def _tandf_table_deadline(timeout_ms: int | None) -> float | None:
    if timeout_ms is None:
        return None
    return time.monotonic() + max(0, int(timeout_ms)) / 1000


def _collect_tandf_csv_table_entries(
    links: Any,
    start: int,
    stop: int,
    deadline: float | None,
    result: dict[str, Any],
) -> list[dict[str, str]]:
    entries: list[dict[str, str]] = []
    controls = links.evaluate_all(
        """(nodes, bounds) => nodes.slice(bounds.start, bounds.stop).map(node => ({
            controlsId: node.id || (node.parentElement && node.parentElement.id) || '',
            href: node.getAttribute('href') || ''
        }))""",
        {"start": start, "stop": stop},
    )
    for index, control in enumerate(controls, start=start):
        if deadline is not None and time.monotonic() >= deadline:
            result["timed_out"] = True
            result["truncated"] = True
            result["tables_unfinished"] = result.get("tables_unfinished", 0) + (
                stop - index
            )
            break
        table_id = normalize_text(str(control.get("controlsId") or "")).removesuffix(
            "-table-wrapper"
        )
        href = normalize_text(str(control.get("href") or ""))
        if not re.fullmatch(r"[A-Za-z0-9_-]+", table_id):
            result["table_failures"] += 1
            continue
        if "/action/downloadTable" not in href:
            result["table_failures"] += 1
            continue
        entries.append({"href": href, "tableId": table_id})
    return entries


def _tandf_csv_batch_budget_ms(
    deadline: float | None,
    entry_count: int,
) -> int:
    if deadline is not None:
        return int((deadline - time.monotonic()) * 1000)
    worker_rounds = (
        entry_count + _TANDF_TABLE_FETCH_CONCURRENCY - 1
    ) // _TANDF_TABLE_FETCH_CONCURRENCY
    return worker_rounds * _TANDF_TABLE_FETCH_MS


def _fetch_tandf_csv_table_batch(
    page: Any,
    entries: list[dict[str, str]],
    deadline: float | None,
    result: dict[str, Any],
) -> list[Any]:
    if not entries:
        return []
    remaining_ms = _tandf_csv_batch_budget_ms(deadline, len(entries))
    if remaining_ms <= 0:
        result["timed_out"] = True
        return []
    recovery_deadline = min(
        deadline or float("inf"), time.monotonic() + remaining_ms / 1000
    )
    try:
        batch = page.evaluate(
            _TANDF_FETCH_TABLE_CSV_BATCH_SCRIPT,
            {
                "entries": entries,
                "perTableTimeoutMs": _TANDF_TABLE_FETCH_MS,
                "totalTimeoutMs": remaining_ms,
                "concurrency": _TANDF_TABLE_FETCH_CONCURRENCY,
            },
        )
    except Exception:
        return []
    raw_results: object
    if isinstance(batch, list):
        raw_results = batch
    elif isinstance(batch, Mapping):
        if batch.get("timedOut"):
            result["timed_out"] = True
        result["table_fetch_concurrency"] = max(0, int(batch.get("concurrency") or 0))
        raw_results = batch.get("results")
    else:
        return []
    if not isinstance(raw_results, list):
        return []

    if navigator_for(page) is None:
        return raw_results
    for index, response in enumerate(raw_results):
        if not isinstance(response, dict):
            continue
        entry = entries[index]
        if recover_get_result(
            page, urljoin(page.url, entry["href"]), response, deadline=recovery_deadline
        ):
            remaining = int((recovery_deadline - time.monotonic()) * 1000)
            if remaining <= 0:
                break
            retried = page.evaluate(
                _TANDF_FETCH_TABLE_CSV_BATCH_SCRIPT,
                {
                    "entries": [entry],
                    "perTableTimeoutMs": min(_TANDF_TABLE_FETCH_MS, remaining),
                    "totalTimeoutMs": remaining,
                    "concurrency": 1,
                },
            )
            retried = (
                retried.get("results", []) if isinstance(retried, Mapping) else retried
            )
            if isinstance(retried, list) and retried:
                raw_results[index] = {**retried[0], "index": index}
    return raw_results


def _tandf_csv_rows(response: Mapping[str, Any]) -> list[list[str]]:
    if not response.get("ok"):
        raise ValueError("T&F table CSV request was not successful")
    content_type = normalize_text(str(response.get("contentType") or ""))
    csv_text = str(response.get("text") or "")
    if "csv" not in content_type.lower() or not csv_text.strip():
        raise ValueError("T&F table endpoint did not return CSV")
    rows = []
    # csv's per-field ceiling is process-wide. Restore it after this reader.
    with _CSV_LIMIT_LOCK:
        previous = csv.field_size_limit(len(csv_text))
        try:
            for row in csv.reader(io.StringIO(csv_text)):
                cells = [normalize_text(cell) for cell in row]
                if any(cells):
                    rows.append(cells)
        finally:
            csv.field_size_limit(previous)
    if not rows:
        raise ValueError("T&F table CSV did not contain rows")
    return rows


_TANDF_INJECT_TABLE_BATCH_SCRIPT = (
    """entries => {
    const inject = ("""
    + _TANDF_INJECT_TABLE_SCRIPT
    + """);
    return entries.map(entry => { try { return Boolean(inject(entry)); } catch (error) { return false; } });
}"""
)


def _apply_tandf_table_batch(
    page: Any,
    payloads: list[dict[str, Any]],
    result: dict[str, Any],
    counter: str,
) -> set[str]:
    if not payloads:
        return set()
    try:
        applied = page.evaluate(_TANDF_INJECT_TABLE_BATCH_SCRIPT, payloads)
    except Exception:
        applied = []
    if not isinstance(applied, list):
        applied = []
    hydrated: set[str] = set()
    for index, payload in enumerate(payloads):
        if index < len(applied) and applied[index]:
            result["tables_hydrated"] += 1
            result[counter] += 1
            hydrated.add(payload["tableId"])
        else:
            result["table_failures"] += 1
    return hydrated


def _hydrate_tandf_csv_table_batch(
    page: Any,
    entries: list[dict[str, str]],
    batch_results: list[Any],
    deadline: float | None,
    result: dict[str, Any],
) -> set[str]:
    payloads: list[dict[str, Any]] = []
    for index, entry in enumerate(entries):
        if deadline is not None and time.monotonic() >= deadline:
            result["timed_out"] = True
            result["table_failures"] += len(entries) - index
            result["tables_unfinished"] = result.get("tables_unfinished", 0) + (
                len(entries) - index
            )
            break
        response = batch_results[index] if index < len(batch_results) else None
        try:
            if not isinstance(response, Mapping):
                raise ValueError("T&F table CSV request was not successful")
            payloads.append(
                {
                    "tableId": entry["tableId"],
                    "caption": normalize_text(response.get("caption")),
                    "rows": _tandf_csv_rows(response),
                }
            )
        except Exception:
            result["table_failures"] += 1
    if deadline is not None and time.monotonic() >= deadline:
        result["timed_out"] = True
        result["table_failures"] += len(payloads)
        result["tables_unfinished"] = result.get("tables_unfinished", 0) + len(payloads)
        return set()
    hydrated = _apply_tandf_table_batch(page, payloads, result, "csv_tables_hydrated")
    from ..source_snapshot import browser_inputs

    if inputs := browser_inputs.get():
        for entry, response in zip(entries, batch_results, strict=False):
            if entry["tableId"] in hydrated:
                table_map = inputs.parameters.setdefault("table_csv", {})
                name = f"table-{len(table_map) + 1:03d}.csv"
                table_map[entry["tableId"]] = name
                inputs.resources[name] = response["text"].encode()
    return hydrated


def _tandf_embedded_rows(value: Any) -> list[list[str]]:
    if not isinstance(value, list):
        return []
    rows = [
        [normalize_text(cell) for cell in row] for row in value if isinstance(row, list)
    ]
    return [row for row in rows if any(row)]


def _hydrate_tandf_embedded_tables_from_page(
    page: Any,
    hydrated_table_ids: set[str],
    deadline: float | None,
    result: dict[str, Any],
) -> None:
    if deadline is not None and time.monotonic() >= deadline:
        result["timed_out"] = True
        result["truncated"] = True
        return
    start = 0
    total: int | None = None
    while total is None or start < total:
        if deadline is not None and time.monotonic() >= deadline:
            result["timed_out"] = True
            result["truncated"] = True
            if total is not None:
                result["tables_unfinished"] = result.get("tables_unfinished", 0) + max(
                    0, total - start
                )
            return
        try:
            embedded = page.evaluate(
                _TANDF_READ_EMBEDDED_TABLES_SCRIPT,
                {
                    "start": start,
                    "batchSize": _TANDF_TABLE_BATCH_SIZE,
                },
            )
        except Exception:
            result["embedded_table_error"] = True
            return
        if not isinstance(embedded, Mapping):
            return
        total = max(0, int(embedded.get("total") or 0))
        result["embedded_tables"] = total
        entries = embedded.get("tables")
        if not isinstance(entries, list):
            return
        payloads: list[dict[str, Any]] = []
        for entry in entries:
            if not isinstance(entry, Mapping):
                result["table_failures"] += 1
                continue
            table_id = normalize_text(str(entry.get("tableId") or ""))
            if table_id in hydrated_table_ids:
                continue
            rows = _tandf_embedded_rows(entry.get("rows"))
            if not re.fullmatch(r"[A-Za-z0-9_-]+", table_id) or not rows:
                result["table_failures"] += 1
                continue
            payloads.append(
                {
                    "tableId": table_id,
                    "caption": normalize_text(entry.get("caption")),
                    "rows": rows,
                }
            )
        if deadline is not None and time.monotonic() >= deadline:
            result["timed_out"] = True
            result["truncated"] = True
            result["tables_unfinished"] = result.get("tables_unfinished", 0) + len(
                payloads
            )
            return
        hydrated_table_ids.update(
            _apply_tandf_table_batch(page, payloads, result, "embedded_tables_hydrated")
        )
        start += _TANDF_TABLE_BATCH_SIZE
