"""Dependency phase helper executed INSIDE the install container (stdlib only).

Modes (``SHPA_INSTALL_MODE``):
* ``check``   - no network: verify the requirements are already satisfied by the image
               (``pip install --no-index`` succeeds only if nothing must be downloaded);
* ``install`` - explicit network policy: ``pip install --target /deps`` (optionally from
               ``SHPA_INDEX_URL``, e.g. a controlled mirror).
Always records the Python version and the resolved package set to ``/deps/.shpa_install.json``.
Requirement files are fixed paths chosen by the operator, never taken from the repository.
"""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys

DEPS = "/deps"
REPORT = os.path.join(DEPS, ".shpa_install.json")


def _pip(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - fixed interpreter, controlled arguments
        [sys.executable, "-m", "pip", "--disable-pip-version-check", "--no-input", *args],
        capture_output=True,
        text=True,
        check=False,
    )


def main() -> int:
    mode = os.environ.get("SHPA_INSTALL_MODE", "check")
    files = [f for f in os.environ.get("SHPA_REQUIREMENTS", "").split(":") if f]
    present = [f for f in files if os.path.isfile(os.path.join("/work", f))]
    result: dict[str, object] = {
        "mode": mode,
        "python_version": platform.python_version(),
        "requirements": present,
        "returncode": 0,
        "output": "",
    }
    if present:
        req_args: list[str] = []
        for name in present:
            req_args += ["-r", os.path.join("/work", name)]
        if mode == "install":
            index = os.environ.get("SHPA_INDEX_URL")
            extra = ["--index-url", index] if index else []
            proc = _pip("install", "--no-cache-dir", "--target", DEPS, *extra, *req_args)
        else:
            proc = _pip("install", "--no-index", "--no-cache-dir", "--dry-run", *req_args)
        result["returncode"] = proc.returncode
        result["output"] = (proc.stdout + proc.stderr)[-6000:]
    freeze = (
        _pip("list", "--format=freeze", "--path", DEPS)
        if mode == "install"
        else _pip("list", "--format=freeze")
    )
    result["packages"] = sorted(line for line in freeze.stdout.splitlines() if "==" in line)
    with open(REPORT, "w", encoding="utf-8") as handle:
        json.dump(result, handle)
    print(result["output"])
    return int(result["returncode"] != 0)


if __name__ == "__main__":
    raise SystemExit(main())
