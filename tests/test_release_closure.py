"""Dependency closure of a single-file Worker bundle: a bundle that still imports a module that is not inside it must fail release validation BEFORE deployment,
even when its SHA-256 matches the manifest exactly (a hash only says which bytes; closure says whether those bytes can run alone)."""
import os, shutil, tempfile, unittest
from unittest import mock
from quorum import release_manifest as rm

C1, C2 = "a" * 40, "b" * 40
OK = {"python": {"passed": 5, "failed": 0}, "javascript": {"passed": 3, "failed": 0}}
GOOD = "const x = 1;\nexport default { fetch() { return new Response('ok'); } };\n"


def write(path, text):
    with open(path, "wb") as f:
        f.write(text.encode())


class Closure(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)

    def bundle(self, text):
        p = os.path.join(self.d, "w.mjs")
        write(p, text)
        return p

    def test_self_contained_bundle_passes(self):
        self.assertEqual(rm.closure_problems(self.bundle(GOOD)), [])

    def test_the_failure_that_reached_cloudflare_is_caught_locally(self):
        for spec in ("./ctrader.mjs", "./research-v12.mjs", "./v12-acceptance.mjs"):
            w = rm.closure_problems(self.bundle(f'import {{a}} from "{spec}";\n' + GOOD))
            self.assertTrue(any(spec in x for x in w), spec)
        w = rm.closure_problems(self.bundle('import * as V12 from "./research-v12.mjs";\n' + GOOD))
        self.assertTrue(w)

    def test_every_static_form_is_refused(self):
        for line in ('import "./side.mjs";', 'export * from "./x.mjs";', 'export {a} from "./x.mjs";', 'import d from "node:fs";', 'import e from "cloudflare:workers";',
                     'import u from "https://example.invalid/x.mjs";'):
            self.assertTrue(rm.closure_problems(self.bundle(line + "\n" + GOOD)), line)

    def test_allowed_specifiers_are_the_only_exception(self):
        p = self.bundle('import {a} from "./ok.mjs";\n' + GOOD)
        self.assertEqual(rm.closure_problems(p, allowed_specifiers=["./ok.mjs"]), [])
        self.assertTrue(rm.closure_problems(p, allowed_specifiers=["./other.mjs"]))

    def test_dynamic_import_and_require_are_refused_in_code(self):
        self.assertTrue(any("dynamic" in x for x in rm.closure_problems(self.bundle('async function f(){ return await import("./x.mjs"); }\n' + GOOD))))
        self.assertTrue(any("dynamic" in x for x in rm.closure_problems(self.bundle('const m = `${ import("./x.mjs") }`;\n' + GOOD))))
        self.assertTrue(any("require" in x for x in rm.closure_problems(self.bundle('const m = require("./x.js");\n' + GOOD))))

    def test_regex_literals_holding_quotes_cannot_hide_a_later_dynamic_import_or_require(self):
        # a text scanner that mishandles a regular-expression literal containing a quote loses track of what is code; the syntax tree does not
        for prefix in ("const r = /[\"']/;", "const r = /'/;", 'const r = /"/;', "const r = /`/;", "const r = /['\"`]+/g;", "const r = /\\//;",
                       "const r = /[/'\"]/;", "const t = x.replace(/'/g, \"\"), u = y.replace(/\"/g, '');"):
            self.assertTrue(any("dynamic" in w for w in rm.closure_problems(self.bundle(prefix + '\nasync function f(){ return import("./x.mjs"); }\n' + GOOD))), prefix)
            self.assertTrue(any("require" in w for w in rm.closure_problems(self.bundle(prefix + '\nconst m = require("./x.js");\n' + GOOD))), prefix)

    def test_template_substitutions_nested_templates_and_comments(self):
        self.assertTrue(any("dynamic" in w for w in rm.closure_problems(self.bundle('const a = `x ${ `y ${ import("./z.mjs") }` } z`;\n' + GOOD))))
        self.assertTrue(any("require" in w for w in rm.closure_problems(self.bundle('const a = `${ {a:1}.a + require("./z.js") }`;\n' + GOOD))))
        self.assertTrue(any("dynamic" in w for w in rm.closure_problems(self.bundle('/* ` */ // \'\nconst q = import("./x.mjs");\n' + GOOD))))
        self.assertEqual(rm.closure_problems(self.bundle('/* import("a") require("b") */ // import("c")\nconst s = `import("d") require("e")`;\n' + GOOD)), [])

    def test_escaped_identifiers_and_spacing_do_not_evade_the_scan(self):
        self.assertTrue(any("require" in w for w in rm.closure_problems(self.bundle('const m = r\\u0065quire("./x.js");\n' + GOOD))))
        self.assertTrue(any("require" in w for w in rm.closure_problems(self.bundle('const m = require /* c */ ( "./x.js" );\n' + GOOD))))
        self.assertTrue(any("dynamic" in w for w in rm.closure_problems(self.bundle('const m = import /* c */\n( "./x.mjs" );\n' + GOOD))))
        self.assertTrue(any("dynamic" in w for w in rm.closure_problems(self.bundle('const m = import(`./${name}.mjs`);\n' + GOOD))))

    def test_member_calls_and_plain_words_are_not_false_positives(self):
        text = 'const o = { import(x){ return x; }, require(x){ return x; } };\no.import("a"); o.require("b");\nconst typeOfRequire = typeof require;\nexport const n = "require(x) import(y)";\n'
        self.assertEqual(rm.closure_problems(self.bundle(text + GOOD.replace("export default", "export const d2 =").replace("};\n", "};\n"))), [])

    def test_static_forms_are_still_reported_by_the_module_parser_alongside_the_tree_scan(self):
        w = rm.closure_problems(self.bundle('import {a} from "./s.mjs";\nconst d = import("./d.mjs");\nconst r = require("./r.js");\n' + GOOD))
        self.assertEqual(sum("unresolved module dependency" in x for x in w), 1)
        self.assertTrue(any("dynamic" in x for x in w) and any("require" in x for x in w))

    def test_parser_failure_or_disagreement_fails_closed(self):
        with mock.patch.object(rm, "_CLOSURE_SCRIPT", "process.stdout.write('not json')"):
            self.assertTrue(any("could not be checked" in x for x in rm.closure_problems(self.bundle(GOOD))))
        with mock.patch.object(rm, "_CLOSURE_SCRIPT", rm._CLOSURE_SCRIPT.replace("internal/deps/acorn/acorn/dist/acorn", "internal/deps/acorn/missing")):
            w = rm.closure_problems(self.bundle(GOOD))
        self.assertTrue(w and any("could not be validated" in x for x in w))

    def test_words_in_comments_strings_and_pages_are_not_dependencies(self):
        text = '// the only import (vta-runner.mjs) is stripped\n/* import("x") */\nconst a = "import(y)";\nconst b = `<script>import(z)</script>`;\n' + GOOD
        self.assertEqual(rm.closure_problems(self.bundle(text)), [])

    def test_unparseable_or_unreadable_or_unverifiable_fails_closed(self):
        self.assertTrue(rm.closure_problems(self.bundle("export default {")))
        self.assertTrue(rm.closure_problems(os.path.join(self.d, "missing.mjs")))
        with mock.patch.object(rm.subprocess, "run", side_effect=FileNotFoundError("node")):
            w = rm.closure_problems(self.bundle(GOOD))
        self.assertTrue(any("could not be checked" in x for x in w))


class GateRejectsAnUnclosedBundleThatMatchesItsHash(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.pkg = os.path.join(self.d, "package")
        os.makedirs(self.pkg)
        write(os.path.join(self.pkg, "rules.mjs"), "export const x=1;\n")

    def gate(self, bundle_text):
        b = os.path.join(self.d, "worker.single.mjs")
        write(b, bundle_text)
        m = rm.build(self.pkg, package_version="1", public_commit=C1, private_commit=C2, tests=OK, bundle_path=b)
        pin = rm.write(m, self.pkg)
        return rm.release_gate(self.pkg, expected_version="1", expected_manifest_sha256=pin, expected_public_commit=C1, expected_private_commit=C2,
                               required_modules=["rules.mjs"], bundle_path=b)

    def test_closed_bundle_passes_the_gate(self):
        self.assertEqual(self.gate(GOOD), [])

    def test_hash_matching_bundle_with_a_missing_module_closes_the_gate(self):
        w = self.gate('import {ctraderRoute} from "./ctrader.mjs";\n' + GOOD)
        self.assertTrue(any("ctrader.mjs" in x and "not self-contained" in x for x in w))
        self.assertFalse(any("SHA-256 differs" in x for x in w))          # the hash was fine; closure is what failed

    def test_verify_with_a_bundle_also_checks_closure(self):
        b = os.path.join(self.d, "w.mjs")
        write(b, 'import "./x.mjs";\n' + GOOD)
        m = rm.build(self.pkg, package_version="1", public_commit=C1, private_commit=C2, tests=OK, bundle_path=b)
        rm.write(m, self.pkg)
        self.assertTrue(any("self-contained" in x for x in rm.verify(self.pkg, bundle_path=b)))


if __name__ == "__main__":
    unittest.main()
