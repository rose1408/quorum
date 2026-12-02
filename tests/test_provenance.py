import tempfile
import unittest
from pathlib import Path
from contextlib import closing
import sqlite3
from quorum.provenance import prospective_start
from quorum.types import Candle
from quorum.backup import backup
from quorum.learning import connect


class ProvenanceTests(unittest.TestCase):
    def test_historical_backfill_never_prospective(self):
        bars=[Candle(t,1,2,1,2) for t in (100,200,300,400)]
        self.assertEqual(prospective_start(bars,2,500),4)
        self.assertEqual(prospective_start(bars,2,300),3)
        self.assertEqual(prospective_start(bars,3,100),3)

    def test_backup_preserves_db_without_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/"source.sqlite3"
            dest=Path(folder)/"backup.sqlite3"
            db=connect(source)
            with db:
                db.execute("INSERT INTO errors VALUES(1,'X','fixture')")
            backup(source,dest)
            with closing(sqlite3.connect(dest)) as copy:
                self.assertEqual(copy.execute("SELECT symbol FROM errors").fetchone(),("X",))
            with self.assertRaises(ValueError):
                backup(source,dest)
            db.close()
