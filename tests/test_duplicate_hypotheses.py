"""Semantic-fingerprint integration: duplicates link to their lineage (shared rejections, shared holdout use, shared trial accounting) without
rejecting, merging or deleting anything. A match is structural similarity, not proof of equivalence."""
import hashlib
import os
import sqlite3
import tempfile
import threading
import unittest
from unittest import mock

from quorum.evolution import register_strategy
from quorum.identity import FP_VERSION, semantic_fingerprint as fp
from quorum.pine_lab import research_round
from quorum.research_ledger import ResearchError, ResearchLedger
from tests.test_pine_lab import SRC, fresh, planted, walk

RENAMED = SRC.replace("len", "length").replace("m = ", "avg = ").replace("> m ", "> avg ").replace("< m ", "< avg ")
COSMETIC = "// my copy\n" + SRC.replace("\nif close > m", "\n\n   \n// entry\nif close > m")


def round_(L, S, src, sym="XAUUSD", prov="P", tf=300, inst=None, candles=None, now=10):
    return research_round(L, S, source=src, candles=candles or planted(3), tf=tf, symbol=sym, provider=prov, now=now, spread=0.5, instrument=inst)


class Fingerprint(unittest.TestCase):
    def test_equal_and_different(self):
        b = fp(SRC, "XAUUSD", "P", 300)
        for same in (RENAMED, COSMETIC, SRC):
            self.assertEqual(b, fp(same, "XAUUSD", "P", 300))
        for diff in (SRC.replace("10,", "12,"), SRC.replace("close < m", "close < m * 0.999"), SRC.replace("strategy.close", "strategy.entry")):
            self.assertNotEqual(b, fp(diff, "XAUUSD", "P", 300))

    def test_settings_are_identity(self):
        a = fp(SRC, "XAUUSD", "P", 300, {"instrument": {"spread": 0.4, "risk": 1}})
        self.assertNotEqual(a, fp(SRC, "XAUUSD", "P", 300, {"instrument": {"spread": 0.5, "risk": 1}}))
        self.assertNotEqual(a, fp(SRC, "XAUUSD", "P", 300, {"instrument": {"spread": 0.4, "risk": 2}}))
        self.assertEqual(a, fp(SRC, "XAUUSD", "P", 300, {"instrument": {"risk": 1, "spread": 0.4}}))

    def test_provider_and_timeframe(self):
        b = fp(SRC, "XAUUSD", "P", 300)
        self.assertNotEqual(b, fp(SRC, "XAUUSD", "Q", 300))
        self.assertNotEqual(b, fp(SRC, "XAUUSD", "P", 900))

    def test_renaming_cannot_merge_different_bindings(self):
        a = "//@version=5\nstrategy('t')\nx = ta.sma(close, 5)\ny = ta.sma(close, 20)\nif x > y\n    strategy.entry('L', strategy.long)\n"
        swapped = "//@version=5\nstrategy('t')\nx = ta.sma(close, 5)\ny = ta.sma(close, 20)\nif y > x\n    strategy.entry('L', strategy.long)\n"
        self.assertNotEqual(fp(a, "XAUUSD", "P", 300), fp(swapped, "XAUUSD", "P", 300))
        import re
        renamed = re.sub(r"\by\b", "slow", re.sub(r"\bx\b", "fast", a))
        self.assertEqual(fp(a, "XAUUSD", "P", 300), fp(renamed, "XAUUSD", "P", 300))

    def test_a_variable_named_like_a_builtin_is_not_merged_with_the_builtin(self):
        user = "//@version=5\nstrategy('t')\nhigh2 = close\nif close > high2\n    strategy.entry('L', strategy.long)\n"
        shadow = "//@version=5\nstrategy('t')\nhigh = close\nif close > high\n    strategy.entry('L', strategy.long)\n"
        builtin = "//@version=5\nstrategy('t')\nz = close\nif close > high\n    strategy.entry('L', strategy.long)\n"
        self.assertNotEqual(fp(shadow, "XAUUSD", "P", 300), fp(builtin, "XAUUSD", "P", 300))
        self.assertNotEqual(fp(user, "XAUUSD", "P", 300), fp(builtin, "XAUUSD", "P", 300))

    def test_unsupported_constructs_raise(self):
        with self.assertRaises(Exception):
            fp('//@version=5\nstrategy("x")\na = matrix.new<float>(2, 2)\n', "XAUUSD", "P", 300)

    def test_version_is_recorded(self):
        self.assertEqual(FP_VERSION, "sfp-1")


class Lineage(unittest.TestCase):
    def test_new_then_duplicates_share_lineage_and_nothing_is_rewritten(self):
        db, L, S = fresh(self)
        first = round_(L, S, SRC)
        self.assertEqual(first["lineage"]["relation"], "NEW")
        for seed, variant in ((4, RENAMED), (5, COSMETIC)):
            same_data = round_(L, S, variant, now=11)
            self.assertEqual(same_data["status"], "HYPOTHESIS_ALREADY_INVESTIGATED")                   # shared governance: same hypothesis, same data
            rep = round_(L, S, variant, candles=planted(seed), now=11)                                    # new data: allowed, same lineage
            self.assertEqual(rep["lineage"]["relation"], "SEMANTIC_MATCH")
            self.assertEqual(rep["lineage"]["lineage_root"], first["lineage"]["lineage_root"])
        base = register_strategy(source=SRC, language="pine", symbol="XAUUSD", provider="P", timeframe=300, settings={}).artifact_id
        self.assertEqual(L.identity(base)["relation"], "NEW")                       # the original record is untouched
        self.assertEqual(L.lineage_accounting(first["lineage"]["lineage_root"])["distinct_hypotheses"] >= 1, True)

    def test_identical_reupload_is_exact_not_a_second_hypothesis(self):
        db, L, S = fresh(self)
        a = round_(L, S, SRC)
        b = round_(L, S, SRC, now=12)
        self.assertEqual(b["status"], "HYPOTHESIS_ALREADY_INVESTIGATED")
        c = round_(L, S, SRC, candles=planted(4), now=13)
        self.assertEqual(c["lineage"]["lineage_root"], a["lineage"]["lineage_root"])
        self.assertEqual(db.execute("SELECT COUNT(*) FROM rl_identity WHERE source_sha256=?", (hashlib.sha256(SRC.encode()).hexdigest(),)).fetchone()[0], 1)

    def test_duplicate_cannot_obtain_a_fresh_holdout(self):
        db, L, S = fresh(self)
        candles = planted(3)
        first = round_(L, S, SRC, candles=candles)
        spent = db.execute("SELECT COUNT(*) FROM rl_holdouts").fetchone()[0]
        again = round_(L, S, RENAMED, candles=candles, now=20)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM rl_holdouts").fetchone()[0], spent)         # no second look at the same range
        self.assertIn(again["status"], ("REFUSED", "ALREADY_RESEARCHED", "NO_CANDIDATE", "REJECTED", "HYPOTHESIS_ALREADY_INVESTIGATED"))
        if spent:
            self.assertNotEqual(again["status"], "QUALIFIED")

    def test_rejection_history_is_shared(self):
        db, L, S = fresh(self)
        first = round_(L, S, SRC)
        root = first["lineage"]["lineage_root"]
        round_(L, S, RENAMED, now=15)
        acct = L.lineage_accounting(root)
        self.assertGreaterEqual(acct["artifacts"], 2)
        self.assertEqual(acct["distinct_hypotheses"] >= 1, True)
        self.assertEqual(acct["rejections"], db.execute(
            "SELECT COUNT(*) FROM rl_rejections WHERE artifact_id IN (SELECT artifact_id FROM rl_states WHERE root_id=?)", (root,)).fetchone()[0])

    def test_legitimate_challenger_is_not_blocked(self):
        db, L, S = fresh(self)
        a = round_(L, S, SRC)
        challenger = SRC.replace("10,", "30,")
        b = round_(L, S, challenger, now=30)
        self.assertEqual(b["lineage"]["relation"], "NEW")
        self.assertNotEqual(b["lineage"]["lineage_root"], a["lineage"]["lineage_root"])

    def test_execution_assumptions_separate_lineages(self):
        db, L, S = fresh(self)
        a = round_(L, S, SRC, inst={"point_value": 1.0})
        b = round_(L, S, SRC, inst={"point_value": 2.0}, now=11)
        self.assertEqual(b["lineage"]["relation"], "NEW")
        self.assertNotEqual(a["lineage"]["lineage_root"], b["lineage"]["lineage_root"])

    def test_other_provider_or_timeframe_is_independent(self):
        db, L, S = fresh(self)
        a = round_(L, S, SRC)
        for kw in ({"prov": "Q"}, {"tf": 900}):
            b = round_(L, S, SRC, now=11, **kw)
            self.assertEqual(b["lineage"]["relation"], "NEW")
            self.assertNotEqual(b["lineage"]["lineage_root"], a["lineage"]["lineage_root"])

    def test_unsupported_script_keeps_exact_identity_only(self):
        db, L, S = fresh(self)
        rep = research_round(L, S, source='//@version=5\nstrategy("x")\na = matrix.new<float>(2, 2)\n', candles=walk(1), tf=300, symbol="XAUUSD", provider="P", now=1, spread=0.5)
        self.assertEqual(rep["status"], "UNSUPPORTED")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM rl_identity").fetchone()[0], 0)

    def test_fingerprint_collision_is_flagged_not_rejected(self):
        db, L, S = fresh(self)
        with mock.patch("quorum.identity.semantic_fingerprint", return_value="c" * 64):
            a = round_(L, S, SRC)
            b = round_(L, S, SRC.replace("10,", "30,"), candles=planted(4), now=11)
        self.assertEqual(b["lineage"]["relation"], "SEMANTIC_MATCH")
        self.assertFalse(L.identity(b["baseline"]["artifact"])["same_source_sha"])          # flagged as different source: further evaluation, no auto-reject
        self.assertNotEqual(b["status"], "REJECTED_AS_DUPLICATE")

    def test_identity_rows_are_append_only(self):
        db, L, S = fresh(self)
        round_(L, S, SRC)
        with self.assertRaises(sqlite3.DatabaseError):
            db.execute("UPDATE rl_identity SET lineage_root='x'")
        with self.assertRaises(sqlite3.DatabaseError):
            db.execute("DELETE FROM rl_identity")

    def test_existing_records_without_identity_still_work(self):
        db, L, S = fresh(self)
        base = register_strategy(source=SRC, language="pine", symbol="XAUUSD", provider="P", timeframe=300, settings={})
        S.save(base)
        L.open(base.artifact_id, now=1)                                                      # pre-existing tracked artifact, no identity row
        self.assertIsNone(L.identity(base.artifact_id))
        rep = round_(L, S, SRC, now=40)
        self.assertEqual(rep["lineage"]["relation"], "NEW")                                  # not retroactively merged
        self.assertEqual(L._root(base.artifact_id), base.artifact_id)

    def test_concurrent_duplicate_registration_yields_one_lineage(self):
        path = os.path.join(tempfile.mkdtemp(), "l.db")
        ResearchLedger(sqlite3.connect(path))
        roots, errors = [], []

        def worker(i):
            try:
                c = sqlite3.connect(path, timeout=20, isolation_level=None)
                L = ResearchLedger(c)
                for _ in range(1):
                    c.execute("BEGIN IMMEDIATE")
                    r = L.register_identity(f"art{i}", source_sha256=f"s{i}", semantic_fp="f" * 64, now=i)
                    c.execute("COMMIT")
                    roots.append(r["lineage_root"])
            except Exception as e:                      # pragma: no cover
                errors.append(repr(e))
        ts = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(errors, [])
        self.assertEqual(len(set(roots)), 1)

    def test_holdout_still_refused_for_the_shared_lineage(self):
        db, L, S = fresh(self)
        a, b = "a" * 64, "b" * 64
        for aid, sha in ((a, "1"), (b, "2")):
            L.register_identity(aid, source_sha256=sha, semantic_fp="d" * 64, now=1)
            L.open(aid, root_id=L.identity(aid)["lineage_root"], now=1)
        cs = walk(2, 500)
        tr = L.register_dataset(symbol="XAUUSD", provider="P", timeframe=300, candles=cs[:300], source="t", now=1)
        ho = L.register_dataset(symbol="XAUUSD", provider="P", timeframe=300, candles=cs[300:], source="t", now=1)
        L.consume_holdout(a, training_dataset=tr, holdout_dataset=ho, now=2)
        with self.assertRaises(ResearchError):
            L.consume_holdout(b, training_dataset=tr, holdout_dataset=ho, now=3)


if __name__ == "__main__":
    unittest.main()
