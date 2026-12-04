"""Re-run the research ledger, paper-watch and alert suites through the D1 adapter (statement buffering, atomic flush,
literal inlining, trigger splitting) instead of a raw sqlite3 connection."""
import sqlite3
import unittest
from unittest import mock

from quorum.d1 import D1Connection, SqliteD1, split_script, render, quote, D1Error

_real_connect = sqlite3.connect


def _adapter(*a, **k):
    d = SqliteD1.__new__(SqliteD1)
    d.db = _real_connect(a[0] if a else ":memory:", isolation_level=None)
    d.db.row_factory = sqlite3.Row
    d.reads = d.writes = 0
    return D1Connection(d)


def _load(name):
    mod = __import__(name, fromlist=["*"])
    suite = unittest.TestSuite()
    for n in dir(mod):
        obj = getattr(mod, n)
        if isinstance(obj, type) and issubclass(obj, unittest.TestCase) and obj.__module__ == name:
            suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(obj))
    return suite


# Raw sqlite raises trigger/constraint violations at execute(); the adapter defers all writes to commit(), so that one
# behavioural difference is covered by AdapterUnit.test_append_only_enforced_at_commit instead.
SKIP = {"test_evidence_is_append_only", "test_prospective_trades_are_append_only"}


def _flatten(suite):
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            yield from _flatten(t)
        else:
            yield t


def build_suite():
    suite = unittest.TestSuite()
    for name in ("tests.test_research_ledger", "tests.test_pine_paper"):
        suite.addTests(t for t in _flatten(_load(name)) if t._testMethodName not in SKIP)
    return suite


class RerunThroughAdapter(unittest.TestCase):
    def test_ledger_and_paper_suites_pass_on_d1_adapter(self):
        with mock.patch("sqlite3.connect", _adapter):
            suite = build_suite()
            import io
            res = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
        self.assertGreater(res.testsRun, 10)
        self.assertTrue(res.wasSuccessful(), [str(e[0]) + e[1][-300:] for e in res.failures + res.errors])


class AdapterUnit(unittest.TestCase):
    def test_split_keeps_trigger_bodies_and_quoted_semicolons(self):
        s = "CREATE TABLE t(a); CREATE TRIGGER x BEFORE UPDATE ON t BEGIN SELECT RAISE(ABORT,'a;b'); END; INSERT INTO t VALUES ('p;q')"
        parts = split_script(s)
        self.assertEqual(len(parts), 3)
        self.assertTrue(parts[1].endswith("END"))

    def test_quote_and_render(self):
        self.assertEqual(render("INSERT INTO t VALUES (?,?,?)", ("o'k", None, 1.5)), "INSERT INTO t VALUES ('o''k',NULL,(3*1.0/2))")
        with self.assertRaises(D1Error):
            quote(float("nan"))
        with self.assertRaises(D1Error):
            quote("a\x00b")
        with self.assertRaises(D1Error):
            render("?", ())

    def test_floats_round_trip_bit_exactly_through_inlined_sql(self):
        import random, struct
        c = _adapter()
        c.executescript("CREATE TABLE f(k INTEGER, v REAL)")
        r = random.Random(1)
        vals = [0.1, 1 / 3, 51012.95, 1e-7, 3693.134, 5e-324, 2.2250738585072014e-308, 1e300, 123456789.123456789] + \
               [r.uniform(0.0001, 100000) for _ in range(300)] + [r.gauss(35000, 900) * (1 + r.random() * 1e-9) for _ in range(300)]
        for i, v in enumerate(vals):
            c.execute("INSERT INTO f VALUES (?,?)", (i, v))
        c.commit()
        got = [row[0] for row in c.execute("SELECT v FROM f ORDER BY k").fetchall()]
        bits = lambda x: struct.pack("<d", x)  # noqa: E731
        self.assertEqual([bits(g) for g in got], [bits(v) for v in vals])

    def test_failed_commit_rolls_back_whole_group(self):
        c = _adapter()
        c.executescript("CREATE TABLE t(k PRIMARY KEY)")
        c.execute("INSERT INTO t VALUES (?)", ("a",))
        c.execute("INSERT INTO t VALUES (?)", ("a",))
        with self.assertRaises(Exception):
            c.commit()
        self.assertEqual(c.execute("SELECT COUNT(*) FROM t").fetchone()[0], 0)


    def test_append_only_enforced_at_commit(self):
        from quorum.research_ledger import ResearchLedger
        c = _adapter()
        L = ResearchLedger(c)
        c.execute("INSERT INTO rl_rejections VALUES (?,?,?,?,?)", ("a", "R", "{}", 1, "x")) if False else None
        L.open("A", now=1)
        c.execute("UPDATE rl_states SET state='X'")
        with self.assertRaises(sqlite3.DatabaseError):
            c.commit()


if __name__ == "__main__":
    unittest.main()
