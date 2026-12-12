"""Owner-operated local browser alpha. No public or unsupervised fallback."""

import argparse
import signal
import sys
from collections.abc import Sequence
from pathlib import Path

from novelty_harness.web.config import read_private_settings
from novelty_harness.web.jobs import JobStore
from novelty_harness.web.launch import create_launcher
from novelty_harness.web.macos_guard import build_native_guard
from novelty_harness.web.server import create_server


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Novcheck private loopback alpha")
    parser.add_argument("--config", type=Path, default=Path.home() / ".config/novcheck/alpha.env")
    args = parser.parse_args(argv)
    if sys.platform != "darwin":
        print("Production startup currently requires Darwin; Linux qualification remains open.")
        return 1
    try:
        config = args.config.absolute()
        settings = read_private_settings(config)
        if settings.live_smoke_run:
            # A single-run smoke configuration must never back the browser service.
            raise ValueError("live smoke configuration is not a service configuration")
    except (OSError, ValueError):
        print("Private server configuration is missing or invalid. Configure it before startup.")
        return 1
    try:
        settings.data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        library = build_native_guard(settings.data_dir / "native-guard")
        launcher = create_launcher(config=config, library=library, cwd=Path.cwd())
        jobs = JobStore(settings.data_dir / "jobs", launcher=launcher)
        server = create_server(settings, jobs)
    except (OSError, ValueError, RuntimeError):
        print(
            "Private alpha startup failed; preserved configuration and evidence were not removed."
        )
        return 1
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    print(f"Novcheck private alpha: http://{settings.host}:{settings.port}", flush=True)
    print(
        "Formal acceptance remains open. Use the private workspace password to sign in.", flush=True
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
