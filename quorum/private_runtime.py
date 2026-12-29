"""Activation of the private Python strategy overlay for the research runner. OFF by default: with QUORUM_PRIVATE_MODE unset or "off" this module does
nothing and the runner behaves exactly as before (public implementations). It contains no strategy logic.

QUORUM_PRIVATE_MODE=required  -> the runner may start strategy work only after the private package was fully verified (location, exact version, pinned
manifest hash, every module hash, no symlinks). Verified modules replace their public namesakes in sys.modules BEFORE the runner imports them, from the
verified bytes only. Any failure raises PrivateModuleMissing: there is never a fallback to the public or a stub implementation, and `main` exits without
starting research (exit code 3) so the missing heartbeat is the visible signal. Only .py modules under an allow-listed package folder are loaded.
"""
from __future__ import annotations

import os
import sys

from .private_loader import PrivateModuleMissing, PrivatePackage

ENV_MODE = "QUORUM_PRIVATE_MODE"
ALLOWED_FOLDERS = ("agents",)        # private/<folder>/<name>.py  ->  quorum.<folder>.<name>


def mode(environ=None) -> str:
    v = (os.environ if environ is None else environ).get(ENV_MODE, "off").strip().lower()
    if v not in ("off", "required"):
        raise PrivateModuleMissing([f"{ENV_MODE} must be 'off' or 'required', got {v!r}"])      # a typo must not silently disable protection
    return v


def activate(environ=None) -> dict:
    """Returns {"mode": "public"} or {"mode": "private", "loaded": [...]} and raises PrivateModuleMissing when required but not verifiable."""
    env = os.environ if environ is None else environ
    if mode(env) == "off":
        return {"mode": "public", "loaded": []}
    pkg = PrivatePackage.open(environ=env)
    loaded = []
    for rel in sorted(pkg.manifest["modules"]):
        if not rel.endswith(".py"):
            continue
        parts = rel[:-3].split("/")
        if len(parts) != 2 or parts[0] not in ALLOWED_FOLDERS:
            raise PrivateModuleMissing([f"{rel}: Python module outside the allowed folders {ALLOWED_FOLDERS}"])
        full, package = f"quorum.{parts[0]}.{parts[1]}", f"quorum.{parts[0]}"
        if full in sys.modules:
            raise PrivateModuleMissing([f"{full}: already imported from the public tree; activate before importing the runner's strategy modules"])
        pkg.load_python(rel, full, package)
        loaded.append(full)
    return {"mode": "private", "loaded": loaded}
