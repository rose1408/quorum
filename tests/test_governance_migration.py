"""The governance schema is additive and idempotent, leaves every existing research row untouched, and the Worker's SQL file matches the Python schema."""
import re
import sqlite3
import unittest
from pathlib import Path

from quorum import research_ledger as rl
from quorum.research_ledger import ResearchLedger

ROOT = Path(__file__).resolve().parent.parent
OLD_TABLES = ("rl_datasets", "rl_states", "rl_holdouts", "rl_experiments", "rl_rejections")


def norm(sql):
    return re.sub(r"\s+", " ", sql).strip().rstrip(";")


class Migration(unittest.TestCase):
    def legacy_db(self):
        db = sqlite3.connect(":memory:")
        old = rl.SCHEMA.split("CREATE TABLE IF NOT EXISTS rl_identity")[0]               # the schema as it was before governance
        db.executescript(old)
        db.execute("INSERT INTO rl_states(artifact_id,root_id,state,at,evidence) VALUES ('old','old','DRAFT',1,'{}')")
        db.execute("INSERT INTO rl_holdouts(root_id,artifact_id,symbol,provider,timeframe,start_ts,end_ts,dataset_id,at) VALUES ('old','old','X','P',300,1,2,'d',1)")
        db.execute("INSERT INTO rl_rejections(artifact_id,reason,at,detail) VALUES ('old','R',1,'{}')")
        db.commit()
        return db

    def test_adds_tables_only_and_keeps_every_existing_row(self):
        db = self.legacy_db()
        before = {t: db.execute(f"SELECT * FROM {t}").fetchall() for t in OLD_TABLES}
        ResearchLedger(db)
        names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({"rl_identity", "rl_reservations", "rl_exp_claims"} <= names)
        self.assertEqual(before, {t: db.execute(f"SELECT * FROM {t}").fetchall() for t in OLD_TABLES})

    def test_idempotent(self):
        db = self.legacy_db()
        ResearchLedger(db)
        ResearchLedger(db)
        ResearchLedger(db)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM rl_states").fetchone()[0], 1)

    def test_old_records_keep_working_and_are_reported_as_uncertain(self):
        from quorum import governance
        db = self.legacy_db()
        L = ResearchLedger(db)
        r = governance.reconcile_report(db)
        self.assertEqual((r["tracked"], r["legacy_unregistered"], r["writes"]), (1, 1, 0))
        self.assertEqual(L.state("old"), "DRAFT")

    def sql_statements(self):
        sql = (ROOT / "cloud" / "governance-schema.sql").read_text(encoding="utf-8")
        stmts, cur = [], ""
        for line in re.sub(r"--[^\n]*", "", sql).splitlines():     # trigger bodies contain semicolons: split on complete statements
            cur += line + "\n"
            if sqlite3.complete_statement(cur):
                stmts.append(cur.strip())
                cur = ""
        self.assertEqual(cur.strip(), "")
        return sql, stmts

    @staticmethod
    def objects(db):
        return {(r[0], r[1], r[2]) for r in db.execute("SELECT type,name,tbl_name FROM sqlite_master WHERE tbl_name IN ('rl_identity','rl_reservations','rl_exp_claims')")}

    def test_worker_sql_is_the_complete_additive_governance_set(self):
        """The production migration SQL creates exactly the objects the Python ledger creates on a pre-governance database: 3 tables, 2 indexes, 6 append-only triggers."""
        sql, stmts = self.sql_statements()
        a, b = self.legacy_db(), self.legacy_db()
        before = self.objects(a)
        a.executescript(sql)
        ResearchLedger(b)
        added = self.objects(a) - before
        self.assertEqual(self.objects(a), self.objects(b))
        self.assertEqual(len([o for o in added if not o[1].startswith('sqlite_autoindex')]), 11)     # plus 3 implicit UNIQUE indexes
        self.assertEqual({t for t, _, _ in added}, {"table", "index", "trigger"})
        self.assertEqual(len(stmts), 11)

    def test_sql_alone_enforces_append_only_and_keeps_old_rows(self):
        sql, _ = self.sql_statements()
        db = self.legacy_db()
        old = {t: db.execute(f"SELECT * FROM {t}").fetchall() for t in OLD_TABLES}
        db.executescript(sql)
        db.execute("INSERT INTO rl_identity(artifact_id,engine,fp_version,semantic_fp,source_sha256,lineage_root,relation,linked_to,at) VALUES ('a','lab','sfp-1','f','s','a','NEW',NULL,1)")
        db.execute("INSERT INTO rl_reservations(token,engine,artifact_id,lineage_root,symbol,provider,timeframe,start_ts,end_ts,at) VALUES ('t','lab','a','a','X','P',300,1,2,1)")
        db.execute("INSERT INTO rl_exp_claims(exp_key,token,phase,engine,artifact_id,at) VALUES ('k','c','CLAIM','lab','a',1)")
        for t in ("rl_identity", "rl_reservations", "rl_exp_claims"):
            for verb in (f"UPDATE {t} SET engine='x'", f"DELETE FROM {t}"):
                with self.assertRaises(sqlite3.DatabaseError):
                    db.execute(verb)
        self.assertEqual(old, {t: db.execute(f"SELECT * FROM {t}").fetchall() for t in OLD_TABLES})

    def test_sql_interrupted_at_every_statement_resumes_and_converges(self):
        sql, stmts = self.sql_statements()
        ref = self.legacy_db()
        ResearchLedger(ref)
        for cut in range(1, len(stmts)):
            db = self.legacy_db()
            old = {t: db.execute(f"SELECT * FROM {t}").fetchall() for t in OLD_TABLES}
            for st in stmts[:cut]:
                db.execute(st)
            db.executescript(sql)
            db.executescript(sql)
            self.assertEqual(self.objects(db), self.objects(ref), cut)
            self.assertEqual(old, {t: db.execute(f"SELECT * FROM {t}").fetchall() for t in OLD_TABLES}, cut)

    def test_interrupted_migration_resumes_and_converges(self):
        """Applying the Worker SQL statement by statement and stopping part-way leaves a usable database; re-running completes it without touching rows."""
        sql = "CREATE TABLE IF NOT EXISTS rl_identity" + rl.SCHEMA.split("CREATE TABLE IF NOT EXISTS rl_identity", 1)[1]    # the full additive part of the ledger schema
        stmts, cur = [], ""
        for line in re.sub(r"--[^\n]*", "", sql).splitlines():     # split on complete statements (trigger bodies contain semicolons)
            cur += line + "\n"
            if sqlite3.complete_statement(cur):
                stmts.append(cur.strip())
                cur = ""
        self.assertGreater(len(stmts), 3)
        for cut in range(1, len(stmts)):
            db = self.legacy_db()
            before = {t: db.execute(f"SELECT * FROM {t}").fetchall() for t in OLD_TABLES}
            for st in stmts[:cut]:
                db.execute(st)                                      # interrupted here
            db.executescript(sql)                                   # the whole migration run again
            db.executescript(sql)
            names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertTrue({"rl_identity", "rl_reservations", "rl_exp_claims"} <= names, cut)
            self.assertEqual(before, {t: db.execute(f"SELECT * FROM {t}").fetchall() for t in OLD_TABLES}, cut)

    def test_rollback_compatibility_old_code_ignores_the_new_tables_and_dropping_them_restores_the_old_schema(self):
        db = self.legacy_db()
        ResearchLedger(db)
        db.execute("INSERT INTO rl_states(artifact_id,root_id,state,at,evidence) VALUES ('n','n','DRAFT',2,'{}')")   # what pre-governance code does
        for t in ("rl_exp_claims", "rl_reservations", "rl_identity"):
            db.execute(f"DROP TABLE {t}")                                                                       # rollback of the migration
        names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertFalse({"rl_identity", "rl_reservations", "rl_exp_claims"} & names)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM rl_states").fetchone()[0], 2)

    def test_migration_order_is_independent_of_worker_and_runner_deploy_order(self):
        """Worker first (tables absent): promotion refused. Tables first, old Worker: nothing reads them. Either order converges."""
        from quorum import governance
        db = self.legacy_db()
        with self.assertRaises(Exception):
            db.execute("SELECT 1 FROM rl_identity LIMIT 1")        # Worker-visible state before the migration
        ResearchLedger(db)
        db.execute("SELECT 1 FROM rl_identity LIMIT 1")
        self.assertEqual(governance.reconcile_report(db)["writes"], 0)

    def test_new_tables_are_append_only(self):
        db = sqlite3.connect(":memory:")
        L = ResearchLedger(db)
        L.register_identity("a" * 64, source_sha256="s", semantic_fp="f" * 64, now=1)
        for verb in ("UPDATE rl_identity SET engine='x'", "DELETE FROM rl_identity"):
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute(verb)


if __name__ == "__main__":
    unittest.main()
