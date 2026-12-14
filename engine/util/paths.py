"""OS-agnostic path helpers (Forge reports Windows paths)."""

import re


def basename(path: str) -> str:
    return re.split(r"[\\/]", path or "")[-1]
