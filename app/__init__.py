"""Financial Research Agents MVP — research and paper simulation only."""
import os
from pathlib import Path


LOCAL_ENV = Path(__file__).resolve().parent.parent / ".env"


def alpaca_credentials() -> tuple[str, str]:
    """Resolve credentials at request time so a newly created local file takes effect."""
    names = ("APCA_API_KEY_ID", "APCA_API_SECRET_KEY")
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
                values[name] = value.strip()
    return values[names[0]], values[names[1]]
