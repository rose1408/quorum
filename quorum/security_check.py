"""Narrow automated safety checks; not a substitute for an independent security audit."""
from __future__ import annotations
import ast
import pathlib
import re
import subprocess

# Static source checks only, never print possible secret values.
PATTERNS=(re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
          re.compile(rb"gh[pousr]_[A-Za-z0-9]{30,}"),
          re.compile(rb"github_pat_[A-Za-z0-9_]{40,}"),
          re.compile(rb"AKIA[A-Z0-9]{16}"))
FORBIDDEN={"order_send","order_check","trade_send","eval","exec"}


def source_findings(root):
    findings=[]
    for path in (root/"quorum").rglob("*.py"):
        tree=ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node,ast.Call):
                name=getattr(node.func,"attr",getattr(node.func,"id",None))
                if name in FORBIDDEN:
                    findings.append((str(path.relative_to(root)),node.lineno,name))
    return findings


def history_findings(root):
    # Scan unique reachable small Git blobs, including ancestors of checked-out HEAD.
    listing=subprocess.check_output(["git","rev-list","--objects","--all","HEAD"],cwd=root).splitlines()
    found=0
    for line in listing:
        oid=line.split(b" ",1)[0].decode("ascii")
        kind=subprocess.check_output(["git","cat-file","-t",oid],cwd=root).strip()
        if kind!=b"blob":
            continue
        size=int(subprocess.check_output(["git","cat-file","-s",oid],cwd=root))
        if size>2_000_000:
            raise ValueError("large Git blob requires separate secret review")
        blob=subprocess.check_output(["git","cat-file","blob",oid],cwd=root)
        if any(p.search(blob) for p in PATTERNS):
            found+=1
    return found


def main():
    root=pathlib.Path(__file__).resolve().parent.parent
    source=source_findings(root)
    history=history_findings(root)
    print("Forbidden source calls:",len(source))
    print("Possible credential-pattern blobs:",history)
    if source or history:
        raise SystemExit(1)
    print("Narrow automated source/history checks passed; independent review still required.")


if __name__=="__main__":
    main()
