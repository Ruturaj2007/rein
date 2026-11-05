"""rein — a harness for LLM video editing.

The model decides *what* to edit; rein owns *how*: deterministic timing at integer
frames, validated edits with exact inverses, an append-only op log, a queryable
index of the footage, and an MCP server so any agent can drive the same timeline a
human does.
"""

from importlib.metadata import PackageNotFoundError, version

# The distribution's metadata is authoritative: it is what `rein --version` should
# report, and it is set in one place (pyproject.toml, or scripts/bump-version.py).
# This fallback is only reached when rein runs from a checkout that was never
# installed, and scripts/bump-version.py keeps it in step.
_FALLBACK_VERSION = "0.13.0"

try:
    __version__ = version("rein-video")
except PackageNotFoundError:  # pragma: no cover - the uninstalled-checkout case
    __version__ = _FALLBACK_VERSION

__all__ = ["__version__"]
