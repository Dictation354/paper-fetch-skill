"""Publisher browser runtime configuration, preparation and status."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ...browser_runtime_policy import (
    BYPARR_PACKAGE_PINS,
    CHROME_VERSION,
    SOLVERR_VERSION,
    browser_label,
    engine_name,
    selected_backend,
    verify_browser_package_versions,
)
from ...browser_runtime_policy import (
    package_versions as installed_package_versions,
)
from ...config import (
    BROWSER_BINARY_PATH_ENV_VAR,
    BROWSER_DRIVER_PATH_ENV_VAR,
    BROWSER_HEADLESS_ENV_VAR,
    BROWSER_TIMEOUT_MS_ENV_VAR,
    BROWSER_USER_AGENT_ENV_VAR,
    parse_positive_int_env,
    resolve_user_data_dir,
)
from ...reason_codes import ERROR, NOT_CONFIGURED, OK, READY
from ...utils import normalize_text, sanitize_filename
from ..base import (
    ProviderFailure,
    ProviderStatusResult,
    build_provider_status_check,
    provider_status_check_from_failure,
)
from . import paths
from .backends import byparr
from .preparation import (
    BROWSER_PACKAGE_PINS,
    browser_cache_dir,
    inspect_chromium,
    package_versions,
    prepare_chromium,
    verify_package_installation,
)
from .profile import PublisherProfileManager, profile_path
from .types import (
    DEFAULT_BROWSER_FULLTEXT_TIMEOUT_MS,
    DEFAULT_BROWSER_RUNTIME_MAX_TIMEOUT_MS,
    BrowserFetchedHtml,
    BrowserRuntimeConfig,
    BrowserWarmResult,
)


def load_runtime_config(
    env: Mapping[str, str], *, provider: str, doi: str
) -> BrowserRuntimeConfig:
    backend = selected_backend(provider=provider)

    def configured(name: str) -> Path | None:
        value = env.get(name, "").strip() if backend == "solverr" else ""
        if not value:
            return None
        path = Path(value).expanduser().resolve()
        if not path.is_file() or not os.access(path, os.X_OK):
            raise ProviderFailure(
                NOT_CONFIGURED, f"{name} is not an executable file: {path}"
            )
        return path

    path = configured(BROWSER_BINARY_PATH_ENV_VAR)
    driver = configured(BROWSER_DRIVER_PATH_ENV_VAR)
    profile_dir = paths.configured_profile_dir(env, backend=backend)
    user_data_dir = paths.configured_user_data_dir(env, backend=backend)
    if profile_dir is None and user_data_dir is None:
        user_data_dir = paths.default_provider_user_data_dir(
            env, provider=provider, backend=backend
        )
    cache = None
    if backend == "solverr":
        try:
            cache = browser_cache_dir(env)
        except Exception as exc:
            raise ProviderFailure(
                NOT_CONFIGURED, f"Solverr cache configuration failed: {exc}"
            ) from exc
    return BrowserRuntimeConfig(
        provider=provider,
        doi=doi,
        artifact_dir=(
            resolve_user_data_dir(env)
            / "publisher-browser-artifacts"
            / provider
            / sanitize_filename(doi)
        ),
        headless=normalize_text(env.get(BROWSER_HEADLESS_ENV_VAR)).lower()
        not in {"0", "false", "no", "off"},
        user_agent=None,
        timeout_ms=parse_positive_int_env(
            env,
            BROWSER_TIMEOUT_MS_ENV_VAR,
            default=DEFAULT_BROWSER_RUNTIME_MAX_TIMEOUT_MS,
        ),
        fulltext_timeout_ms=parse_positive_int_env(
            env,
            BROWSER_TIMEOUT_MS_ENV_VAR,
            default=DEFAULT_BROWSER_FULLTEXT_TIMEOUT_MS,
        ),
        driver_path=str(driver) if driver else None,
        binary_path=str(path) if path is not None else None,
        profile_dir=profile_dir,
        user_data_dir=user_data_dir,
        backend=backend,
        browser_cache_dir=cache,
        solverr_timeout_ms=(
            parse_positive_int_env(
                env,
                BROWSER_TIMEOUT_MS_ENV_VAR,
                default=DEFAULT_BROWSER_RUNTIME_MAX_TIMEOUT_MS,
            )
            if normalize_text(env.get(BROWSER_TIMEOUT_MS_ENV_VAR))
            else None
        ),
    )


def ensure_runtime_ready(config: BrowserRuntimeConfig) -> None:
    if config.backend == "byparr":
        byparr.verify_packages()
        return
    verify_package_installation()


def verify_runtime_package_installation() -> None:
    from importlib import import_module

    for name in verify_browser_package_versions():
        import_module(name.replace("-", "_"))


def create_runtime_manager(
    config: BrowserRuntimeConfig, *, runtime_context: Any = None
) -> PublisherProfileManager:
    return PublisherProfileManager(config, runtime_context=runtime_context)


def prepare_runtime(
    config: BrowserRuntimeConfig, *, runtime_context: Any = None
) -> Path:
    if config.backend == "byparr":
        return byparr.prepare_executable(config)
    return prepare_chromium(config, runtime_context=runtime_context)


def probe_runtime_status(
    env: Mapping[str, str],
    *,
    provider: str,
    doi: str = "probe://browser/status",
) -> ProviderStatusResult:
    checks = []
    backend = selected_backend(provider=provider)
    engine = engine_name(backend)
    label = browser_label(backend)
    if backend == "byparr":
        pins = BYPARR_PACKAGE_PINS
        versions = installed_package_versions(backend=backend)
    else:
        pins = BROWSER_PACKAGE_PINS
        versions = package_versions()
    package_ready = versions == pins
    details = {
        "backend": backend,
        "engine": engine,
        "packages": {name: name in versions for name in pins},
        "package_versions": versions,
        "required_versions": pins,
        "package_ready": package_ready,
    }
    available = False
    runtime_details: dict[str, Any] = {"backend": backend, "engine": engine}
    try:
        config = load_runtime_config(env, provider=provider, doi=doi)
        path, version, installed = config.binary_path, None, bool(config.binary_path)
        if backend == "byparr" and package_ready:
            byparr.verify_packages()
            executable, version, installed = byparr.inspect_executable()
            path = str(executable)
        elif config.browser_cache_dir is not None and package_ready:
            runtime_details.update(
                solverr_version=SOLVERR_VERSION,
                chromedriver_version=None if config.driver_path else CHROME_VERSION,
                version_check="on_launch",
            )
            executable, version, installed = inspect_chromium(
                config.browser_cache_dir, config.binary_path, config.driver_path
            )
            path = str(executable)
        if backend == "solverr":
            from .service_dependencies import (
                dependencies_ready,
                dependency_directory,
                required_versions,
                stealth_supported,
            )

            bundled = Path(__file__).resolve().parents[2] / "_solverr_dependencies"
            dependencies = (
                bundled
                if dependencies_ready(bundled)
                else dependency_directory(
                    config.browser_cache_dir or browser_cache_dir(env)
                )
            )
            runtime_details.update(
                available_engines=["chrome", "stealth"]
                if stealth_supported()
                else ["chrome"],
                service_dependencies_path=str(dependencies),
                service_dependencies_ready=dependencies_ready(dependencies),
                service_required_versions=required_versions(),
            )
        available = package_ready and installed
        runtime_details.update(
            headless=config.headless,
            timeout_ms=config.timeout_ms,
            binary_path_configured=bool(config.binary_path),
            driver_path_configured=bool(config.driver_path),
            profile_dir_configured=bool(config.profile_dir),
            user_data_dir_configured=bool(paths.configured_user_data_dir(env)),
            profile_dir=str(profile_path(config)),
            browser_user_agent_ignored=bool(
                normalize_text(env.get(BROWSER_USER_AGENT_ENV_VAR))
            ),
            package_ready=package_ready,
            runtime_installed=installed,
            runtime_path=path,
            runtime_version=version,
            runtime_state="ready" if installed else "missing",
            download_required=package_ready and not installed,
        )
        checks.append(
            build_provider_status_check(
                "runtime_env",
                OK if available else NOT_CONFIGURED,
                f"{label} is configured."
                if available
                else f"{label} dependencies or executable are missing.",
                details=runtime_details,
            )
        )
    except ProviderFailure as exc:
        checks.append(provider_status_check_from_failure("runtime_env", exc))
    except (OSError, ValueError, LookupError) as exc:
        checks.append(build_provider_status_check("runtime_env", ERROR, str(exc)))

    checks.extend(
        [
            build_provider_status_check(
                "playwright_dependency",
                OK if package_ready else NOT_CONFIGURED,
                "Pinned browser Python packages are installed."
                if package_ready
                else "Install the pinned browser Python packages with paper-fetch-skill[browser].",
                details=details,
            ),
            build_provider_status_check(
                "browser_runtime",
                OK if available else NOT_CONFIGURED,
                f"{engine.capitalize()} executable is installed."
                if available
                else f"First browser use prepares the {('Solverr Chrome and ChromeDriver' if backend == 'solverr' else 'Invisible')} executable when the Python packages are installed.",
                details=runtime_details,
            ),
        ]
    )
    status = (
        ERROR
        if any(check.status == ERROR for check in checks)
        else READY
        if all(check.status == OK for check in checks)
        else NOT_CONFIGURED
    )
    return ProviderStatusResult(
        provider=provider,
        status=status,
        available=status == READY,
        official_provider=True,
        missing_env=[],
        notes=[],
        checks=checks,
    )


def fetch_html_with_browser(
    candidate_urls: list[str],
    *,
    publisher: str,
    config: BrowserRuntimeConfig,
    **kwargs: Any,
) -> BrowserFetchedHtml:
    from .html_fetcher import fetch_browser_html

    return fetch_browser_html(
        candidate_urls, publisher=publisher, config=config, **kwargs
    )


def warm_browser_context(
    candidate_urls: list[str],
    *,
    publisher: str,
    config: BrowserRuntimeConfig,
    browser_context_seed: Mapping[str, Any] | None = None,
    runtime_context: Any | None = None,
    lightweight: bool = False,
) -> BrowserWarmResult:
    from .html_fetcher import warm_browser_html_context

    return warm_browser_html_context(
        candidate_urls,
        publisher=publisher,
        config=config,
        browser_context_seed=browser_context_seed,
        runtime_context=runtime_context,
        lightweight=lightweight,
    )
