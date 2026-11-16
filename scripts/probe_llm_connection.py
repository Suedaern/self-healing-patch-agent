"""Measure HTTP connection set-up to the Ollama endpoint (no generation, no model load).

    python scripts/probe_llm_connection.py \
        --url http://localhost:11434 --url http://127.0.0.1:11434 \
        --samples 10 --output experiments/measurements/ollama-connection-probe.json

For every URL: resolver order, fresh-connection latency (new client per request) and
reused-connection latency (one client) of ``GET /api/version``. See
``app/benchmark/connection_probe.py``.
"""

from __future__ import annotations

import argparse
import json
import platform
import sys
from datetime import UTC, datetime
from pathlib import Path

from app.benchmark.connection_probe import probe_connection


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Probe LLM endpoint connection set-up.")
    parser.add_argument("--url", action="append", required=True, help="repeatable")
    parser.add_argument("--samples", type=int, default=10)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)
    if args.samples < 1:
        parser.error("--samples must be >= 1")
    result = {
        "measured_at": datetime.now(UTC).isoformat(),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "method": "GET /api/version; fresh = new HTTP client per request, reused = one client "
        "(first request sets up the connection)",
        "probes": [probe_connection(url, samples=args.samples) for url in args.url],
    }
    text = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(text.encode("utf-8"))
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
