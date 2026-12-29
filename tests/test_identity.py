import unittest

from quorum.identity import semantic_fingerprint as fp
from tests.test_pine_lab import SRC


def v(s, sym="XAUUSD", prov="P", tf=300):
    return fp(s, sym, prov, tf)


class SemanticIdentity(unittest.TestCase):
    def test_cosmetic_changes_keep_the_fingerprint(self):
        base = v(SRC)
        self.assertEqual(base, v(SRC.replace("\nif close > m", "\n\n\n// note\nif close > m")))
        self.assertEqual(base, v(SRC.replace("m = ta.sma(close, len)", "m = ta.sma(close,len)   // average")))

    def test_renamed_variables_keep_the_fingerprint(self):
        self.assertEqual(v(SRC), v(SRC.replace("len", "length")))

    def test_behavioural_changes_alter_it(self):
        base = v(SRC)
        for changed in (SRC.replace("10,", "11,"), SRC.replace("ta.sma", "ta.ema"), SRC.replace("close > m", "close >= m")):
            self.assertNotEqual(base, v(changed))

    def test_market_provider_timeframe_are_part_of_identity(self):
        base = v(SRC)
        self.assertNotEqual(base, v(SRC, sym="US30"))
        self.assertNotEqual(base, v(SRC, prov="Q"))
        self.assertNotEqual(base, v(SRC, tf=900))

    def test_known_limit_is_documented_not_hidden(self):
        # a reordered-operand rewrite is a different fingerprint: the check is a floor, not proof of novelty
        self.assertNotEqual(v(SRC), v(SRC.replace("close > m", "m < close")))


if __name__ == "__main__":
    unittest.main()
