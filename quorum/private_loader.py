"""Fail-closed loader for the private strategy package, and the neutral-stub guard. PREPARED, NOT WIRED: nothing in the runner, discovery, Worker or reports calls
this yet, and production is not switched to a private package.

Rules this module enforces:
* The package must exist, match the expected version, match the pinned manifest hash (when one is pinned) and every module must match the manifest. Anything
  else raises PrivateModuleMissing (code PRIVATE_MODULE_MISSING). There is never a fallback to a stub or to the public implementation.
* A module is read once, hashed, and imported from those same bytes, so a file swapped after the check cannot be the file that runs.
* A strategy carrying the NEUTRAL_STUB marker is refused by `reject_stub` unless the caller is explicitly a test fixture run.
Standard library only; contains no strategy logic."""
from __future__ import annotations

import importlib.abc
import importlib.util
import os
import sys
import types

from . import release_manifest as rm

NEUTRAL_STUB = "NEUTRAL_STUB"
PRIVATE_MODULE_MISSING = "PRIVATE_MODULE_MISSING"
ENV_DIR, ENV_VERSION, ENV_PIN = "QUORUM_PRIVATE_PACKAGE_DIR", "QUORUM_PRIVATE_PACKAGE_VERSION", "QUORUM_PRIVATE_MANIFEST_SHA256"


class PrivateModuleMissing(RuntimeError):
    code = PRIVATE_MODULE_MISSING

    def __init__(self, reasons):
        self.reasons = list(reasons)
        super().__init__(f"{PRIVATE_MODULE_MISSING}: " + "; ".join(self.reasons))

    def record(self) -> dict:
        """What the runner would store instead of doing any strategy work."""
        return {"status": PRIVATE_MODULE_MISSING, "reasons": self.reasons, "strategy_work_done": False}


class StubRejected(RuntimeError):
    pass


class PrivatePackage:
    def __init__(self, directory: str, manifest: dict):
        self.directory, self.manifest = directory, manifest

    @classmethod
    def open(cls, directory: str | None = None, *, expected_version: str | None = None, expected_manifest_sha256: str | None = None, environ=None):
        """Open and fully verify the package. With no arguments the location, version and pin come from the environment. A version and a pinned manifest hash
        are both REQUIRED: a package that merely matches its own manifest (an attacker can rewrite both) is not accepted."""
        env = os.environ if environ is None else environ
        directory = directory or env.get(ENV_DIR)
        expected_version = expected_version or env.get(ENV_VERSION)
        expected_manifest_sha256 = expected_manifest_sha256 or env.get(ENV_PIN)
        reasons = []
        if not directory:
            reasons.append("package location is not configured")
        if not expected_version:
            reasons.append("expected package version is not configured")
        if not expected_manifest_sha256:
            reasons.append("pinned manifest hash is not configured")
        if reasons:
            raise PrivateModuleMissing(reasons)
        raw = rm.read_manifest_bytes(directory)                      # read ONCE: the bytes that are hashed against the pin are the bytes that are parsed and kept
        if raw is None:
            raise PrivateModuleMissing(["manifest is missing or unreadable"])
        reasons = rm.verify_bytes(directory, raw, expected_version=expected_version, expected_manifest_sha256=expected_manifest_sha256)
        if reasons:
            raise PrivateModuleMissing(reasons)
        return cls(directory, rm.parse(raw))

    def read(self, rel: str) -> bytes:
        """The bytes of one declared module, re-hashed at the moment of reading."""
        digest = self.manifest["modules"].get(rel)
        if digest is None:
            raise PrivateModuleMissing([f"{rel}: not declared in the manifest"])
        data = rm.read_module_bytes(self.directory, rel)             # refuses symlinks (directories too), traversal and non-regular files
        if data is None:
            raise PrivateModuleMissing([f"{rel}: unsafe path, symlink, missing or unreadable"])
        if rm.sha256_bytes(data) != digest:
            raise PrivateModuleMissing([f"{rel}: SHA-256 differs from the manifest"])
        return data

    def load_python(self, rel: str, fullname: str, package: str) -> types.ModuleType:
        """Import a declared Python module as `fullname` through the import machinery, from the verified bytes only (no file is re-read), so its relative
        imports resolve inside the public package (for example package='quorum.agents', fullname='quorum.agents._x'). It is placed in sys.modules for the
        duration of the import and removed again if the import fails."""
        if not rel.endswith(".py"):
            raise PrivateModuleMissing([f"{rel}: not a Python module"])
        if fullname.rpartition(".")[0] != package:
            raise PrivateModuleMissing([f"{rel}: module name {fullname!r} is not inside package {package!r}"])
        loader = _VerifiedBytesLoader(fullname, os.path.join(self.directory, rel), self.read(rel))
        spec = importlib.util.spec_from_loader(fullname, loader, origin=loader.path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[fullname] = mod
        try:
            loader.exec_module(mod)
        except BaseException:
            sys.modules.pop(fullname, None)
            raise
        return mod


class _VerifiedBytesLoader(importlib.abc.SourceLoader):
    """Serves the bytes that were hashed against the manifest; never touches the file system again and never writes bytecode."""

    def __init__(self, fullname, path, data):
        self.fullname, self.path, self._data = fullname, path, data

    def get_filename(self, fullname):
        return self.path

    def get_data(self, path):
        if path != self.path:
            raise OSError(path)
        return self._data


def is_stub(obj) -> bool:
    return getattr(obj, "marker", None) == NEUTRAL_STUB or (isinstance(obj, dict) and obj.get("marker") == NEUTRAL_STUB) or getattr(obj, "NEUTRAL_STUB", False) is True


def reject_stub(obj, *, test_fixture_run: bool = False):
    """Registration, the runner, the Worker rule loader and the report writers call this on any strategy or rule set they are about to use for real work."""
    if is_stub(obj) and not test_fixture_run:
        raise StubRejected(f"{NEUTRAL_STUB} strategies cannot be registered or run outside a test fixture run")
    return obj


class NeutralStubStrategy:
    """Public stand-in with the interface of a strategy and no behaviour: it never produces a signal."""
    marker = NEUTRAL_STUB
    name = "neutral-stub"

    def on_candle(self, *_a, **_k):
        return None

    def signals(self, candles):
        return [None] * len(candles)
