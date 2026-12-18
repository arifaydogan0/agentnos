"""Example JSON command protocol responder (synthetic, not an LLM)."""

import json
import sys

from .adapters.demo import demo_response
from .domain import PROTOCOL_VERSION, Role


def main() -> int:
    try:
        request = json.load(sys.stdin)
        if request.get("protocol_version") != PROTOCOL_VERSION:
            return 2
        print(json.dumps(demo_response(Role(request["role"]), int(request["attempt"]))))
        return 0
    except (ValueError, TypeError, KeyError, AttributeError):
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
