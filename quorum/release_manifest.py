"""Release manifest: build and verify. Generic, contains no strategy logic and no market data.

A manifest lists every module of a private strategy package with its SHA-256, the commits and test counts the release was built from, and optionally the
SHA-256 of the production bundle. `verify` is the deployment gate: any difference (a changed byte, a missing module, an undeclared extra module, a different
bundle, failed tests, a different public commit) returns a list of reasons, and an empty list is the only pass. Standard library only."""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re

SCHEMA = 1
MANIFEST_NAME = "MANIFEST.json"
MODULE_SUFFIXES = (".py", ".mjs", ".pine")        # every file of these kinds in a package is a module and must be declared
COMMIT = re.compile(r"^[0-9a-f]{40}$")
SHA = re.compile(r"^[0-9a-f]{64}$")


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def module_files(package_dir: str) -> list:
    """Relative POSIX paths of every module file under the package directory (the manifest itself excluded). Symlinks are refused by `verify`."""
    out = []
    for root, dirs, files in os.walk(package_dir):
        dirs.sort()
        for name in sorted(files):
            rel = os.path.relpath(os.path.join(root, name), package_dir).replace(os.sep, "/")
            if rel != MANIFEST_NAME and (name.endswith(MODULE_SUFFIXES) or os.path.islink(os.path.join(root, name))):
                out.append(rel)
    return sorted(out)


def build(package_dir: str, *, package_version: str, public_commit: str, private_commit: str, tests: dict, bundle_path: str | None = None,
          now: datetime.datetime | None = None) -> dict:
    """Manifest for the package as it is now. `tests` is {"python": {"passed": n, "failed": n}, "javascript": {...}} as measured by the caller."""
    mods = {rel: sha256_file(os.path.join(package_dir, rel)) for rel in module_files(package_dir)}
    m = {"schema": SCHEMA, "package_version": str(package_version), "public_commit": public_commit, "private_commit": private_commit, "tests": tests,
         "modules": mods, "created_at": (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")}
    if bundle_path:
        m["bundle"] = {"name": os.path.basename(bundle_path), "sha256": sha256_file(bundle_path)}
    return m


def dumps(manifest: dict) -> bytes:
    return (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()


def write(manifest: dict, package_dir: str) -> str:
    p = os.path.join(package_dir, MANIFEST_NAME)
    with open(p, "wb") as f:
        f.write(dumps(manifest))
    return sha256_file(p)


def load(package_dir: str) -> dict:
    with open(os.path.join(package_dir, MANIFEST_NAME), "rb") as f:
        m = json.loads(f.read())
    if not isinstance(m, dict):
        raise ValueError("manifest is not an object")
    return m


def verify(package_dir: str, *, expected_version: str | None = None, expected_manifest_sha256: str | None = None, expected_public_commit: str | None = None,
           bundle_path: str | None = None, require_tests_passed: bool = False) -> list:
    """Every reason the package must not be used or deployed; an empty list means all checks passed. Never raises for a bad package."""
    why = []
    mpath = os.path.join(package_dir or "", MANIFEST_NAME)
    if not package_dir or not os.path.isdir(package_dir):
        return ["package directory is missing"]
    if not os.path.isfile(mpath):
        return ["manifest is missing"]
    if expected_manifest_sha256 is not None and sha256_file(mpath) != expected_manifest_sha256:
        why.append("manifest hash differs from the pinned hash")
    try:
        m = load(package_dir)
    except Exception as exc:                                             # unreadable or malformed: nothing else can be trusted
        return why + [f"manifest is unreadable ({type(exc).__name__})"]
    if m.get("schema") != SCHEMA:
        why.append("unsupported manifest schema")
    mods = m.get("modules")
    if not isinstance(mods, dict) or not mods:
        return why + ["manifest lists no modules"]
    for key in ("public_commit", "private_commit"):
        if not isinstance(m.get(key), str) or not COMMIT.match(m[key]):
            why.append(f"manifest {key} is not a full commit hash")
    if expected_version is not None and m.get("package_version") != str(expected_version):
        why.append(f"package version {m.get('package_version')!r} is not the expected {expected_version!r}")
    if expected_public_commit is not None and m.get("public_commit") != expected_public_commit:
        why.append("manifest was built from a different public commit")
    for rel, digest in mods.items():
        p = os.path.join(package_dir, rel)
        if rel.startswith("/") or ".." in rel.split("/") or "\\" in rel:
            why.append(f"unsafe module path {rel!r}")
        elif not isinstance(digest, str) or not SHA.match(digest):
            why.append(f"{rel}: malformed digest")
        elif os.path.islink(p) or not os.path.isfile(p):
            why.append(f"{rel}: missing or not a regular file")
        elif sha256_file(p) != digest:
            why.append(f"{rel}: SHA-256 differs from the manifest")
    try:
        extra = sorted(set(module_files(package_dir)) - set(mods))
    except OSError:
        extra = ["<unreadable package tree>"]
    why += [f"{rel}: module present in the package but not in the manifest" for rel in extra]
    if require_tests_passed:
        t = m.get("tests")
        ok = isinstance(t, dict) and t and all(isinstance(v, dict) and isinstance(v.get("passed"), int) and v["passed"] > 0 and v.get("failed") == 0 for v in t.values())
        if not ok:
            why.append("manifest does not show every test suite passing")
    if bundle_path is not None:
        b = m.get("bundle")
        if not isinstance(b, dict) or not os.path.isfile(bundle_path):
            why.append("bundle is missing from the manifest or from disk")
        elif sha256_file(bundle_path) != b.get("sha256"):
            why.append("bundle SHA-256 differs from the manifest")
    return why


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Build or verify a private-package release manifest.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("package_dir")
    b.add_argument("--version", required=True)
    b.add_argument("--public-commit", required=True)
    b.add_argument("--private-commit", required=True)
    b.add_argument("--python-passed", type=int, required=True)
    b.add_argument("--python-failed", type=int, required=True)
    b.add_argument("--js-passed", type=int, required=True)
    b.add_argument("--js-failed", type=int, required=True)
    b.add_argument("--bundle")
    v = sub.add_parser("verify")
    v.add_argument("package_dir")
    v.add_argument("--version")
    v.add_argument("--manifest-sha256")
    v.add_argument("--public-commit")
    v.add_argument("--bundle")
    v.add_argument("--require-tests-passed", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "build":
        m = build(a.package_dir, package_version=a.version, public_commit=a.public_commit, private_commit=a.private_commit,
                  tests={"python": {"passed": a.python_passed, "failed": a.python_failed}, "javascript": {"passed": a.js_passed, "failed": a.js_failed}}, bundle_path=a.bundle)
        print(write(m, a.package_dir))
        return 0
    why = verify(a.package_dir, expected_version=a.version, expected_manifest_sha256=a.manifest_sha256, expected_public_commit=a.public_commit, bundle_path=a.bundle,
                 require_tests_passed=a.require_tests_passed)
    for w in why:
        print("FAIL:", w)
    print("PASS" if not why else "GATE CLOSED")
    return 0 if not why else 1


if __name__ == "__main__":
    raise SystemExit(main())
