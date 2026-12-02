import tempfile
import unittest
from pathlib import Path
from quorum.scheduler import control,reconcile
from quorum.learning import connect
from quorum.dashboard_pages import PAGES,page_data,render_page


class SchedulerDashboardTests(unittest.TestCase):
    def test_interrupted_job_recovery(self):
        with tempfile.TemporaryDirectory() as folder:
            db=control(Path(folder)/"control.sqlite3")
            reconcile(db,[{"symbol":"X"}],100)
            db.execute("UPDATE jobs SET state='running',heartbeat=100")
            db.commit()
            reconcile(db,[{"symbol":"X"}],150)
            self.assertEqual(db.execute("SELECT state,due FROM jobs").fetchone(),("queued",150))
            db.close()

    def test_every_page_reads_empty_database(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"research.sqlite3"
            db=connect(path)
            db.close()
            for page in PAGES:
                if page!="dashboard":
                    self.assertIn("Orders disabled",render_page(page,page_data(path,page)))
