"""Reject duplicate JSON object keys that can silently change a lock graph."""

import json
from pathlib import Path
import sys


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


for argument in sys.argv[1:]:
    try:
        json.loads(Path(argument).read_text(), object_pairs_hook=unique_object)
    except (OSError, ValueError) as error:
        sys.exit(f"{argument}: {error}")
