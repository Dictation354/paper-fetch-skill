"""Private loopback host for the verified native Solverr application."""

from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path


def main():
    root = Path(sys.argv[1]).parent
    settings = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    sys.path[:0] = [settings["dependencies"], *settings["site_paths"]]
    sys.dont_write_bytecode = True
    from paper_fetch.providers.browser_runtime.process_lifetime import _watch_controller

    shutdown = threading.Event()
    if len(sys.argv) > 2:
        fd = int(sys.argv[2])
        os.set_inheritable(fd, False)
        threading.Thread(
            target=_watch_controller, args=(fd, shutdown, root), daemon=True
        ).start()
    while not (root / "start").exists():
        if shutdown.wait(0.01):
            return
    if shutdown.is_set():
        return
    sys.path.insert(0, settings["source"])
    import certifi

    # Mirror Solverr's __main__ in this private interpreter only.
    os.environ["REQUESTS_CA_BUNDLE"] = certifi.where()
    os.environ["SSL_CERT_FILE"] = certifi.where()

    # Display mode is a native setting. Native engine defaults, identity and
    # verification behavior are otherwise untouched.
    os.environ["HEADLESS"] = str(settings["headless"]).lower()
    os.environ["STEALTH_HEADLESS"] = str(settings["headless"]).lower()
    os.environ["STEALTH_ENGINE"] = str(settings["stealth"]).lower()
    os.environ["SE_OFFLINE"] = "true"
    os.environ.pop("SE_CHROMEDRIVER", None)

    from paper_fetch.providers.browser_runtime.native_service import serve

    serve(root, settings, shutdown)


if __name__ == "__main__":
    main()
