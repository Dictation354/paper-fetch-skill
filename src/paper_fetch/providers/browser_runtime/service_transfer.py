"""JSON results and private local files at the native service boundary."""

from __future__ import annotations

from dataclasses import asdict, is_dataclass
from pathlib import Path
from uuid import uuid4


def encode(value, root: Path):
    if isinstance(value, bytes):
        path = root / "transfers" / uuid4().hex
        path.parent.mkdir(exist_ok=True, mode=0o700)
        path.write_bytes(value)
        return {"paper_fetch_bytes": str(path)}
    if isinstance(value, Path):
        return str(value)
    if is_dataclass(value) and not isinstance(value, type):
        return encode(asdict(value), root)
    if isinstance(value, dict):
        return {key: encode(item, root) for key, item in value.items()}
    if isinstance(value, (tuple, list, set, frozenset)):
        return [encode(item, root) for item in value]
    return value


def decode(value, root: Path):
    if isinstance(value, dict):
        if set(value) == {"paper_fetch_bytes"}:
            path = Path(value["paper_fetch_bytes"])
            if not path.resolve().is_relative_to(root.resolve()):
                raise ValueError("Service transfer escaped its private directory")
            content = path.read_bytes()
            path.unlink()
            return content
        return {key: decode(item, root) for key, item in value.items()}
    if isinstance(value, list):
        return [decode(item, root) for item in value]
    return value


def source_inputs_result(inputs):
    return {
        "primary": inputs.primary,
        "parameters": inputs.parameters,
        "resources": inputs.resources,
        "requests": [
            [asdict(key), url] for key, url in inputs.sources.requests.items()
        ],
        "documents": [asdict(value) for value in inputs.sources.resources.values()],
    }


def adopt_source_inputs(inputs, result):
    from ...extraction.source_ledger import Resource
    from ...models.segments import SourceRef

    inputs.primary = result["primary"]
    inputs.parameters.update(result["parameters"])
    inputs.resources.update(result["resources"])
    inputs.sources.requests.update(
        (SourceRef(**key), url) for key, url in result["requests"]
    )
    for value in result["documents"]:
        value = dict(value)
        value["parent"] = SourceRef(**value["parent"]) if value["parent"] else None
        value["aliases"] = tuple(SourceRef(**alias) for alias in value["aliases"])
        inputs.sources.add(Resource(**value))


def failure_result(error):
    from ...asset_budget import AssetBudgetExceeded
    from ...http import RequestCancelledError, RequestFailure
    from .._errors import ProviderFailure
    from .._pdf_common import PdfFetchFailure
    from .types import BrowserRuntimeFailure

    if isinstance(error, RequestFailure):
        return {
            "type": "request",
            "values": {
                "status_code": error.status_code,
                "message": str(error),
                "body": error.body,
                "headers": error.headers,
                "url": error.url,
                "retry_after_seconds": error.retry_after_seconds,
                "error_category": error.error_category,
                "reason_code": error.reason_code,
                "retryable": error.retryable,
            },
        }
    if isinstance(error, PdfFetchFailure):
        return {
            "type": "pdf",
            "values": {
                "kind": error.kind,
                "message": error.message,
                "details": error.details,
            },
        }
    if isinstance(error, ProviderFailure):
        return {
            "type": "provider",
            "values": {
                "code": error.code,
                "message": error.message,
                "retry_after_seconds": error.retry_after_seconds,
                "missing_env": error.missing_env,
                "warnings": error.warnings,
                "trace": [asdict(item) for item in error.trace],
                "diagnostics": asdict(error.diagnostics),
            },
        }
    if isinstance(error, AssetBudgetExceeded):
        return {
            "type": "asset_budget",
            "values": {
                "reason_code": error.reason_code,
                "diagnostic": error.diagnostic,
                "fatal": error.fatal,
            },
        }
    if isinstance(error, RequestCancelledError):
        return {"type": "cancelled", "message": str(error)}
    if isinstance(error, BrowserRuntimeFailure):
        return {
            "type": "browser",
            "values": {
                "kind": error.kind,
                "message": error.message,
                "details": error.details,
                "browser_context_seed": error.browser_context_seed,
            },
        }
    return {
        "type": "browser",
        "values": {
            "kind": "solverr_business_failed",
            "message": str(error) or type(error).__name__,
        },
    }


def restore_failure(value):
    from ...asset_budget import AssetBudgetExceeded
    from ...failure import FailureDiagnostics
    from ...http import RequestCancelledError, RequestFailure
    from ...tracing import TraceEvent
    from .._errors import ProviderFailure
    from .._pdf_common import PdfFetchFailure
    from .types import BrowserRuntimeFailure

    if value["type"] == "cancelled":
        return RequestCancelledError(value["message"])
    fields = dict(value["values"])
    if value["type"] == "request":
        return RequestFailure(**fields)
    if value["type"] == "pdf":
        return PdfFetchFailure(**fields)
    if value["type"] == "provider":
        fields["diagnostics"] = FailureDiagnostics(**fields["diagnostics"])
        fields["trace"] = [TraceEvent(**item) for item in fields["trace"]]
        return ProviderFailure(**fields)
    if value["type"] == "asset_budget":
        return AssetBudgetExceeded(**fields)
    return BrowserRuntimeFailure(**fields)
