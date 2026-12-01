"""Financial Research Agents MVP — research and paper simulation only."""
import os
from pathlib import Path


LOCAL_ENV = Path(__file__).resolve().parent.parent / ".env"


def local_settings(*names: str) -> tuple[str, ...]:
    """Resolve only requested settings, with nonempty environment values taking precedence."""
    values = {name: os.getenv(name, "").strip() for name in names}
    if not all(values.values()):
        try:
            lines = LOCAL_ENV.read_text(encoding="utf-8-sig").splitlines()
        except FileNotFoundError:
            lines = []
        for line in lines:
            name, separator, value = line.partition("=")
            name = name.strip()
            if separator and name in values and not values[name]:
                values[name] = value.strip().strip('"').strip("'")
    return tuple(values[name] for name in names)


def alpaca_credentials() -> tuple[str, str]:
    """Resolve credentials at request time so a newly created local file takes effect."""
    return local_settings("APCA_API_KEY_ID", "APCA_API_SECRET_KEY")
