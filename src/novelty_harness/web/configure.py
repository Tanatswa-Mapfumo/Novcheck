"""Interactive server-only credential setup. Never echo or overwrite secrets."""

import getpass
import json
import os
from collections.abc import Callable
from pathlib import Path

from novelty_harness.web.config import AlphaSettings


def configure_credentials(
    destination: Path,
    *,
    reader: Callable[[str], str] = getpass.getpass,
) -> None:
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("credential file already exists; it was not overwritten")
    key = reader("DeepSeek API key (hidden): ")
    password = reader("Choose your private Novcheck password (at least 12 characters, hidden): ")
    confirmation = reader("Confirm your Novcheck password (hidden): ")
    if password != confirmation:
        raise ValueError("password confirmation differs")
    # Validate through the same settings contract the service loads later.
    AlphaSettings.model_validate({"DEEPSEEK_API_KEY": key, "password": password})
    destination.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write("DEEPSEEK_API_KEY=" + json.dumps(key, ensure_ascii=False) + "\n")
            stream.write(
                "NOVCHECK_ALPHA_PASSWORD=" + json.dumps(password, ensure_ascii=False) + "\n"
            )
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    print("Private credentials saved to " + str(destination) + ". Values were not displayed.")


def main() -> int:
    path = Path.home() / ".config/novcheck/alpha.env"
    try:
        configure_credentials(path)
    except (ValueError, OSError):
        print(
            "Configuration not changed. Check the file does not already exist, and use matching "
            "passwords of at least 12 characters and a nonempty API key."
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
