"""Local single-host persistent scheduler. Research only, no trading permissions."""
from __future__ import annotations

import argparse
import json
import math
import os
import sqlite3
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from .learning import connect,run_market


@contextmanager
def exclusive(path):
    """OS-managed process lock, released by the OS on process exit."""
    with open(path,"a+b") as handle:
        handle.seek(0,2)
        if handle.tell()==0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        if os.name=="nt":
            import msvcrt
            msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name=="nt":
                msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)
            else:
                fcntl.flock(handle,fcntl.LOCK_UN)


def control(path):
    db=sqlite3.connect(path,timeout=15)
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript("""
    CREATE TABLE IF NOT EXISTS jobs (symbol TEXT PRIMARY KEY,due INTEGER NOT NULL,
      state TEXT NOT NULL,attempts INTEGER NOT NULL,heartbeat INTEGER,detail TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY,value TEXT NOT NULL);
    INSERT OR IGNORE INTO settings VALUES('paused','0');
    """)
    return db


def manifest_at(path):
    doc=json.loads(path.read_text(encoding="utf-8"))
    equity=doc.get("equity",1000)
    if isinstance(equity,bool) or not isinstance(equity,(int,float)) or not math.isfinite(equity) or equity<=0:
        raise ValueError("invalid research equity")
    names=[s["symbol"] for s in doc["markets"]]
    if len(set(names))!=len(names) or any(not isinstance(n,str) or not n for n in names):
        raise ValueError("scheduler requires unique market names")
    for s in doc["markets"]:
        interval=s.get("interval_s",3600)
        if isinstance(interval,bool) or not isinstance(interval,int) or interval<60:
            raise ValueError("invalid market interval")
    return doc


def job_worker(manifest,db_path,symbol):
    try:
        with exclusive(str(db_path)+".writer.lock"):
            doc=manifest_at(manifest)
            spec=next(s for s in doc["markets"] if s["symbol"]==symbol)
            db=connect(db_path)
            try:
                with db:
                    status=run_market(db,spec,manifest.parent,doc.get("equity",1000))
                    db.execute("INSERT OR REPLACE INTO worker_status VALUES(?,?,?)",(symbol,int(time.time()),status))
                return 0
            except Exception as exc:
                with db:
                    db.execute("INSERT INTO errors VALUES(?,?,?)",(int(time.time()),symbol,type(exc).__name__))
                    db.execute("INSERT OR REPLACE INTO worker_status VALUES(?,?,?)",(symbol,int(time.time()),"blocked: "+type(exc).__name__))
                return 1
            finally:
                db.close()
    except (BlockingIOError,OSError):
        return 75


def reconcile(db,specs,now):
    with db:
        for spec in specs:
            db.execute("INSERT OR IGNORE INTO jobs VALUES(?,?,'queued',0,NULL,'')",(spec["symbol"],now))
        # Previous scheduler died; the independent child writer lock prevents duplicate writes.
        db.execute("UPDATE jobs SET state='queued',due=?,detail='recovering interrupted job' WHERE state='running' AND heartbeat<?",
                   (now,now-30))


def run_one(db,manifest,db_path,spec,timeout):
    symbol=spec["symbol"]
    now=int(time.time())
    with db:
        db.execute("UPDATE jobs SET state='running',heartbeat=?,detail='' WHERE symbol=?",(now,symbol))
    child=subprocess.Popen([sys.executable,"-m","quorum.scheduler",str(manifest),"--db",str(db_path),"--child",symbol],
                           stdin=subprocess.DEVNULL)
    start=time.monotonic()
    code=None
    try:
        while child.poll() is None:
            with db:
                db.execute("UPDATE jobs SET heartbeat=? WHERE symbol=?",(int(time.time()),symbol))
            if time.monotonic()-start>timeout:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
                code=124
                break
            time.sleep(2)
        if code is None:
            code=child.returncode
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
    finish=int(time.time())
    old=db.execute("SELECT attempts FROM jobs WHERE symbol=?",(symbol,)).fetchone()[0]
    attempts=0 if code==0 else old+1
    delay=spec.get("interval_s",3600) if code==0 else min(3600,60*2**min(attempts,6))
    with db:
        db.execute("UPDATE jobs SET state=?,due=?,attempts=?,heartbeat=?,detail=? WHERE symbol=?",
                   ("idle" if code==0 else "retry",finish+delay,attempts,finish,"ok" if code==0 else "exit "+str(code),symbol))


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("manifest",type=Path)
    p.add_argument("--db",type=Path,default=Path("quorum.sqlite3"))
    p.add_argument("--once",action="store_true")
    p.add_argument("--timeout",type=int,default=900)
    p.add_argument("--pause",action="store_true")
    p.add_argument("--resume",action="store_true")
    p.add_argument("--child",help=argparse.SUPPRESS)
    a=p.parse_args(argv)
    manifest=a.manifest.resolve()
    db_path=a.db.resolve()
    if a.child:
        return job_worker(manifest,db_path,a.child)
    if a.timeout<10 or a.pause and a.resume:
        p.error("invalid scheduler options")
    db=control(str(db_path)+".scheduler.sqlite3")
    try:
        if a.pause or a.resume:
            with db:
                db.execute("UPDATE settings SET value=? WHERE key='paused'",("1" if a.pause else "0",))
            return 0
        with exclusive(str(db_path)+".scheduler.lock"):
            while True:
                doc=manifest_at(manifest)
                specs=doc["markets"]
                reconcile(db,specs,int(time.time()))
                paused=db.execute("SELECT value FROM settings WHERE key='paused'").fetchone()[0]=="1"
                if not paused:
                    for spec in specs:
                        if db.execute("SELECT value FROM settings WHERE key='paused'").fetchone()[0]=="1":
                            break
                        row=db.execute("SELECT due,state FROM jobs WHERE symbol=?",(spec["symbol"],)).fetchone()
                        if row[0]<=time.time() and row[1]!="running":
                            run_one(db,manifest,db_path,spec,a.timeout)
                if a.once:
                    return 0
                time.sleep(5)
    except KeyboardInterrupt:
        return 0
    finally:
        db.close()


if __name__=="__main__":
    raise SystemExit(main())
