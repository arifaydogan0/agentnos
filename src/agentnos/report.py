"""Local report export. Reports are not uploaded, signed, or tamper-proof."""

import json
import os
from pathlib import Path

from .engine import CouncilResult


def serialize(result: CouncilResult) -> str:
    return json.dumps(result.to_dict(), indent=2, ensure_ascii=False) + "\n"


def write_new_report(path: Path, result: CouncilResult) -> None:
    """Create a new report only; never overwrite an existing file."""
    # Exclusive creation prevents accidental overwrite; POSIX mode is owner-only.
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600),
                   "w", encoding="utf-8") as stream:
        stream.write(serialize(result))
