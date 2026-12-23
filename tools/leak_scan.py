"""Scan a Git working tree (tracked and untracked-but-not-ignored files) for credentials, market-data files and derived-result text.
Findings are reported with path and rule only, never the matched value. Exit status 1 when anything is found. Standard library only.
usage: python3 tools/leak_scan.py REPO_DIR [--allow-data PATH ...] [--forbid-text TEXT ...]"""
import json
import os
import re
import subprocess
import sys

CREDENTIAL_RULES = {
    "github-token": re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b|\bgithub_pat_[A-Za-z0-9_]{30,}\b"),
    "private-key-block": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED )?PRIVATE KEY-----"),
    "aws-access-key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "api-key-like": re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    "slack-token": re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"),
    "telegram-bot-token": re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{35}\b"),
    "assigned-secret": re.compile(r"(?i)\b(?:api[_-]?key|secret|token|password|passwd)\b\s*[:=]\s*[\"'][A-Za-z0-9/+_\-]{20,}[\"']"),
}
DATA_EXTENSIONS = {".csv", ".tsv", ".sqlite", ".sqlite3", ".db", ".parquet", ".xlsx", ".xls", ".zip", ".gz", ".hst", ".bi5", ".feather", ".pkl"}
OHLC_ROW = re.compile(r"^\s*[\"']?[\d\-:. TZ/]{8,25}[\"']?\s*[,;\t]\s*-?\d+\.\d+\s*[,;\t]\s*-?\d+\.\d+\s*[,;\t]\s*-?\d+\.\d+\s*[,;\t]\s*-?\d+\.\d+")
DEFAULT_FORBIDDEN_TEXT = ["per trade over 8 years"]          # extend per run; derived result sentences are named in the readiness report, not repeated here
SELF = {"tools/leak_scan.py", "tests/test_private_loader.py"}


def files(root):
    out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=root, capture_output=True, check=True).stdout.decode().split("\0")
    return [f for f in out if f and os.path.isfile(os.path.join(root, f))]


def scan(root, allow_data=(), forbid_text=()):
    findings = []
    forbid = list(DEFAULT_FORBIDDEN_TEXT) + list(forbid_text)
    for rel in files(root):
        if rel in SELF:
            continue
        ext = os.path.splitext(rel)[1].lower()
        path = os.path.join(root, rel)
        if ext in DATA_EXTENSIONS and not any(rel.startswith(a) for a in allow_data):
            findings.append((rel, "data-file-extension"))
            continue
        try:
            raw = open(path, "rb").read()
        except OSError:
            continue
        if b"\0" in raw[:4096]:
            if not any(rel.startswith(a) for a in allow_data):
                findings.append((rel, "binary-file"))
            continue
        text = raw.decode("utf-8", "replace")
        for name, rx in CREDENTIAL_RULES.items():
            if rx.search(text):
                findings.append((rel, name))
        for phrase in forbid:
            if phrase in text:
                findings.append((rel, "forbidden-derived-result-text"))
        rows = sum(1 for ln in text.splitlines()[:5000] if OHLC_ROW.match(ln))
        if rows >= 50 and not any(rel.startswith(a) for a in allow_data):
            findings.append((rel, f"ohlc-rows-in-text({rows}+)"))
        if ext == ".json":
            try:
                d = json.loads(text)
            except ValueError:
                d = None
            if isinstance(d, dict) and "candles" in d and not str(d.get("provenance", "")).startswith("SYNTHETIC"):
                findings.append((rel, "candle-json-without-SYNTHETIC-provenance"))
            elif isinstance(d, list) and len(d) > 200 and all(isinstance(x, list) and len(x) >= 5 for x in d[:20]):
                findings.append((rel, "candle-array-json"))
    return sorted(set(findings))


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    root, allow, forbid, mode = argv[0], [], [], None
    for a in argv[1:]:
        if a in ("--allow-data", "--forbid-text"):
            mode = a
        elif mode == "--allow-data":
            allow.append(a)
        elif mode == "--forbid-text":
            forbid.append(a)
    found = scan(root, allow, forbid)
    for rel, rule in found:
        print(f"{rule}\t{rel}")
    print(f"{len(found)} finding(s) in {root}")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
