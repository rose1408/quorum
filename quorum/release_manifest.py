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
import stat
import subprocess
import tempfile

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
            if rel != MANIFEST_NAME and name.endswith(MODULE_SUFFIXES):
                out.append(rel)
    return sorted(out)


def safe_module_path(package_dir: str, rel) -> str | None:
    """Absolute path of a declared module only if it is a plain relative path whose every component, directories included, is a real (non-symlink)
    entry inside the package and whose last component is a regular file. Anything else returns None."""
    if not isinstance(rel, str) or not rel or "\0" in rel or "\\" in rel or rel.startswith("/") or rel.endswith("/"):
        return None
    parts = rel.split("/")
    if any(x in ("", ".", "..") for x in parts):
        return None
    cur = os.path.abspath(package_dir)
    try:
        for i, x in enumerate(parts):
            cur = os.path.join(cur, x)
            st = os.lstat(cur)
            if stat.S_ISLNK(st.st_mode):
                return None
            if i < len(parts) - 1 and not stat.S_ISDIR(st.st_mode):
                return None
            if i == len(parts) - 1 and not stat.S_ISREG(st.st_mode):
                return None
    except OSError:
        return None
    return cur


def read_module_bytes(package_dir: str, rel) -> bytes | None:
    """The bytes of one module, read once through a no-follow descriptor; None when the path is unsafe or unreadable."""
    p = safe_module_path(package_dir, rel)
    if p is None:
        return None
    try:
        fd = os.open(p, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "rb") as f:
            return f.read()
    except OSError:
        return None


def symlinked_entries(package_dir: str) -> list:
    """Relative paths of every symlink (file or directory) anywhere in the package tree, which is never allowed."""
    out = []
    for root, dirs, files in os.walk(package_dir, followlinks=False):
        for name in dirs + files:
            full = os.path.join(root, name)
            if os.path.islink(full):
                out.append(os.path.relpath(full, package_dir).replace(os.sep, "/"))
    return sorted(out)


_CLOSURE_SCRIPT = (
    "const vm=require('vm'),fs=require('fs');const src=fs.readFileSync(process.argv[1],'utf8');"
    "try{const m=new vm.SourceTextModule(src,{identifier:'bundle'});"
    "process.stdout.write(JSON.stringify({ok:true,static:m.moduleRequests.map(r=>r.specifier)}));}"
    "catch(e){process.stdout.write(JSON.stringify({ok:false,error:String(e&&e.message||e).slice(0,200)}));}")
_DYNAMIC_IMPORT = re.compile(r"(?<![\w$.])import\s*\(")


def _code_only(text: str) -> str:
    """The text with comments and the contents of string and template literals blanked, so words inside prose or embedded pages cannot trigger the dynamic-
    import scan, while code inside template substitutions (`${...}`) is still scanned. A regular-expression literal holding a quote can confuse it; when
    that happens the scan errs towards reporting a problem, never towards hiding one."""
    out, i, n, tmpl = [], 0, len(text), []          # tmpl: stack of brace depths for open template substitutions
    depth = 0
    while i < n:
        c = text[i]
        two = text[i:i + 2]
        if two == "//":
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif two == "/*":
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
        elif c in "\"'":
            j = i + 1
            while j < n and text[j] != c and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            out.append(c + c)
            i = j + 1
        elif c == "`":
            j = i + 1
            while j < n and text[j] != "`":
                if text[j] == "\\":
                    j += 2
                elif text[j:j + 2] == "${":
                    break
                else:
                    j += 1
            if text[j:j + 2] == "${":
                tmpl.append(depth)
                depth += 1
                out.append("`${")
                i = j + 2
            else:
                out.append("``")
                i = j + 1
        elif c == "{":
            depth += 1
            out.append(c)
            i += 1
        elif c == "}":
            depth -= 1
            out.append(c)
            i += 1
            if tmpl and depth == tmpl[-1]:           # closing a template substitution: the template string continues
                tmpl.pop()
                j = i
                while j < n and text[j] != "`":
                    if text[j] == "\\":
                        j += 2
                    elif text[j:j + 2] == "${":
                        break
                    else:
                        j += 1
                if text[j:j + 2] == "${":
                    tmpl.append(depth)
                    depth += 1
                    out.append("${")
                    i = j + 2
                else:
                    out.append("`")
                    i = j + 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


def closure_problems(bundle_path: str, allowed_specifiers=()) -> list:
    """Dependency closure of a Worker bundle that must be deployed as ONE file. Every static import or re-export is read by Node's own module parser (not a
    regular expression), and any specifier that is not explicitly allowed is a problem, so a bundle that still points at `./ctrader.mjs` can never pass.
    Dynamic `import(` and `require("...")` are refused outright. If the parser cannot run, the answer is a problem (fail closed)."""
    try:
        with open(bundle_path, "rb") as f:
            raw = f.read()
        text = raw.decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return [f"bundle unreadable for the dependency check ({type(exc).__name__})"]
    why = []
    try:
        with tempfile.TemporaryDirectory() as d:                       # a private copy, so nothing beside the bundle can influence the parser
            p = os.path.join(d, "bundle.mjs")
            with open(p, "wb") as f:
                f.write(raw)
            r = subprocess.run(["node", "--experimental-vm-modules", "--no-warnings", "-e", _CLOSURE_SCRIPT, p], capture_output=True, text=True, timeout=60, cwd=d)
        res = json.loads(r.stdout) if r.returncode == 0 and r.stdout else None
    except (OSError, subprocess.SubprocessError, ValueError):
        res = None
    if not isinstance(res, dict):
        return ["dependency closure could not be checked (node module parser unavailable)"]
    if not res.get("ok"):
        return [f"bundle is not a valid ES module: {res.get('error')}"]
    allowed = set(allowed_specifiers)
    why += [f"unresolved module dependency {spec!r}: the bundle is not self-contained" for spec in res["static"] if spec not in allowed]
    code = _code_only(text)
    if _DYNAMIC_IMPORT.search(code):
        why.append("bundle contains a dynamic import(...)")
    if re.search(r"(?<![\w$.])require\s*\(", code):
        why.append("bundle contains a require(...) call")
    return why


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


def read_manifest_bytes(package_dir: str) -> bytes | None:
    try:
        path = os.path.join(package_dir, MANIFEST_NAME)
        if not stat.S_ISREG(os.lstat(path).st_mode):                      # a symlink (or anything but a regular file) is refused even where O_NOFOLLOW does not exist
            return None
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "rb") as f:
            return f.read()
    except OSError:
        return None


def parse(manifest_bytes: bytes) -> dict:
    m = json.loads(manifest_bytes)
    if not isinstance(m, dict):
        raise ValueError("manifest is not an object")
    return m


def load(package_dir: str) -> dict:
    raw = read_manifest_bytes(package_dir)
    if raw is None:
        raise ValueError("manifest is missing or unreadable")
    return parse(raw)


def verify_bytes(package_dir: str, manifest_bytes: bytes, *, expected_version: str | None = None, expected_manifest_sha256: str | None = None,
                 expected_public_commit: str | None = None, expected_private_commit: str | None = None, bundle_path: str | None = None,
                 require_tests_passed: bool = False, required_modules=None) -> list:
    """Every reason the package must not be used or deployed, judged against THESE manifest bytes (the caller keeps and parses the same bytes, so the file
    cannot change between the hash check and use). An empty list means all checks passed. Never raises for a bad package."""
    why = []
    if not package_dir or not os.path.isdir(package_dir) or os.path.islink(package_dir):
        return ["package directory is missing or is a symlink"]
    if expected_manifest_sha256 is not None and sha256_bytes(manifest_bytes) != expected_manifest_sha256:
        why.append("manifest hash differs from the pinned hash")
    try:
        m = parse(manifest_bytes)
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
    if expected_private_commit is not None and m.get("private_commit") != expected_private_commit:
        why.append("manifest was built from a different private commit")
    for rel, digest in mods.items():
        if not isinstance(digest, str) or not SHA.match(digest):
            why.append(f"{rel}: malformed digest")
            continue
        data = read_module_bytes(package_dir, rel)
        if data is None:
            why.append(f"{rel}: unsafe path, symlink, missing or not a regular file")
        elif sha256_bytes(data) != digest:
            why.append(f"{rel}: SHA-256 differs from the manifest")
    try:
        extra = sorted(set(module_files(package_dir)) - set(mods))
        why += [f"{rel}: module present in the package but not in the manifest" for rel in extra]
        why += [f"{rel}: symlink inside the package" for rel in symlinked_entries(package_dir)]
    except OSError:
        why.append("package tree is unreadable")
    if required_modules is not None:
        why += [f"{rel}: required module is not in the manifest" for rel in sorted(set(required_modules) - set(mods))]
        why += [f"{rel}: module is not in the required inventory" for rel in sorted(set(mods) - set(required_modules))]
    if require_tests_passed:
        t = m.get("tests")
        ok = isinstance(t, dict) and {"python", "javascript"} <= set(t) and all(
            isinstance(v, dict) and type(v.get("passed")) is int and v["passed"] > 0 and v.get("failed") == 0 for v in t.values())
        if not ok:
            why.append("manifest does not show every test suite passing")
    if bundle_path is not None:
        b = m.get("bundle")
        if not isinstance(b, dict) or not isinstance(b.get("sha256"), str) or not SHA.match(b["sha256"]):
            why.append("manifest has no valid bundle hash")
        elif not os.path.isfile(bundle_path):
            why.append("bundle is missing from disk")
        elif sha256_file(bundle_path) != b["sha256"]:
            why.append("bundle SHA-256 differs from the manifest")
        if os.path.isfile(bundle_path):
            why += closure_problems(bundle_path)                       # a hash only proves which bytes; closure proves those bytes can run alone
    return why


def verify(package_dir: str, **kw) -> list:
    raw = read_manifest_bytes(package_dir or "")
    if raw is None:
        return ["package directory is missing"] if not package_dir or not os.path.isdir(package_dir) else ["manifest is missing"]
    return verify_bytes(package_dir, raw, **kw)


def release_gate(package_dir: str, *, expected_version, expected_manifest_sha256, expected_public_commit, expected_private_commit, required_modules, bundle_path,
                 manifest_bytes: bytes | None = None) -> list:
    """The production deployment gate. Unlike `verify`, nothing is optional: exact public AND private commit identities, the pinned manifest hash, the exact
    module inventory, passing test evidence for both suites, and the production bundle hash must all be supplied and must all match."""
    missing = [n for n, v in (("expected_version", expected_version), ("expected_manifest_sha256", expected_manifest_sha256),
                              ("expected_public_commit", expected_public_commit), ("expected_private_commit", expected_private_commit),
                              ("required_modules", required_modules), ("bundle_path", bundle_path)) if not v]
    if missing:
        return [f"gate input not supplied: {n}" for n in missing]
    for n, v in (("expected_public_commit", expected_public_commit), ("expected_private_commit", expected_private_commit)):
        if not COMMIT.match(str(v)):
            return [f"{n} is not a full commit hash"]
    raw = manifest_bytes if manifest_bytes is not None else read_manifest_bytes(package_dir or "")
    if raw is None:
        return ["manifest is missing"]
    return verify_bytes(package_dir, raw, expected_version=expected_version, expected_manifest_sha256=expected_manifest_sha256,
                        expected_public_commit=expected_public_commit, expected_private_commit=expected_private_commit, bundle_path=bundle_path,
                        require_tests_passed=True, required_modules=list(required_modules))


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
    g = sub.add_parser("gate")
    g.add_argument("package_dir")
    g.add_argument("--version", required=True)
    g.add_argument("--manifest-sha256", required=True)
    g.add_argument("--public-commit", required=True)
    g.add_argument("--private-commit", required=True)
    g.add_argument("--required-modules", required=True, help="file with one module path per line")
    g.add_argument("--bundle", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "gate":
        with open(a.required_modules) as f:
            req = [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]
        why = release_gate(a.package_dir, expected_version=a.version, expected_manifest_sha256=a.manifest_sha256, expected_public_commit=a.public_commit,
                           expected_private_commit=a.private_commit, required_modules=req, bundle_path=a.bundle)
        for w in why:
            print("FAIL:", w)
        print("RELEASE GATE PASS" if not why else "RELEASE GATE CLOSED")
        return 0 if not why else 1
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
