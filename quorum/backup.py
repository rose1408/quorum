"""Local consistent SQLite backup, refusing overwrite and unverified results."""
import argparse
import sqlite3
from contextlib import closing
from pathlib import Path


def backup(source,destination):
    source,destination=Path(source).resolve(),Path(destination).resolve()
    if source==destination or not source.is_file() or destination.exists():
        raise ValueError("source must exist and destination must be new")
    # Exclusive create prevents accidental overwrite even in concurrent invocation.
    with destination.open("xb"):
        pass
    try:
        with closing(sqlite3.connect(source.as_uri()+"?mode=ro",uri=True)) as src:
            with closing(sqlite3.connect(destination)) as dst:
                src.backup(dst)
                if dst.execute("PRAGMA integrity_check").fetchall()!=[("ok",)]:
                    raise ValueError("backup integrity check failed")
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    return destination


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("source")
    p.add_argument("destination")
    a=p.parse_args()
    backup(a.source,a.destination)
    print("Backup integrity check passed; store the backup privately.")


if __name__=="__main__":
    main()
