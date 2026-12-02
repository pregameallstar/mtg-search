"""Rebuild the semantic embedding index reproducibly.

Usage:
    python scripts/rebuild_embeddings.py [--db AllPrintings.sqlite]

The build encodes name + type line + keywords + role tags + oracle text for
every unique English front face (see `mtg.embed.build`). Vectors and metadata
are written atomically to `embeddings/`; a running MCP server picks up the new
index on its next search.
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mtg import embed
from mtg.shared import db_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="AllPrintings.sqlite")
    args = parser.parse_args()

    resolved = db_path(args.db)
    print(f"Building {embed.MODEL_NAME} index (doc v{embed.DOC_VERSION}) from {resolved}")
    count = embed.build(resolved)
    if not count:
        raise SystemExit("Build failed; see embeddings/build_info.json")
    print(f"Indexed {count} cards into {embed.INDEX_DIR}/")


if __name__ == "__main__":
    main()
