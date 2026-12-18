# SPDX-License-Identifier: CC0-1.0 OR 0BSD
"""Every rule's documented bad example is flagged by that rule; its good example is flagged by no rule."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools")]

from examples import EXAMPLES  # noqa: E402
from ios_perf_lint import _engine, _house  # noqa: E402
from ios_perf_lint._rules import RULES  # noqa: E402


def scan(code: str) -> list[str]:
    for s in (_engine.MAIN_TYPES, _engine.CLASS_SUPER, _engine.RASTER_HELPERS, _engine.DECODING_FUNCS):
        s.clear()
    return [h.rule for h in _engine.scan_text("Sources/Example.swift", code)]


class Examples(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _house.configure({}, None)

    def test_every_rule_has_examples(self):
        self.assertEqual(sorted(EXAMPLES), sorted(r.id for r in RULES))

    def test_bad_examples_bite(self):
        for rule, (bad, _) in EXAMPLES.items():
            with self.subTest(rule=rule):
                self.assertIn(rule, scan(bad))

    def test_good_examples_pass(self):
        for rule, (_, good) in EXAMPLES.items():
            with self.subTest(rule=rule):
                on = {r.id for r in RULES if r.default} | {rule}
                self.assertEqual([r for r in scan(good) if r in on], [])


class Docs(unittest.TestCase):
    def test_docs_are_current(self):
        sys.path.insert(0, str(ROOT / "tools"))
        import gen_docs
        for path, text in gen_docs.render().items():
            with self.subTest(path=path):
                self.assertEqual((ROOT / path).read_text(encoding="utf-8"), text,
                                 f"{path} is stale: run python3 tools/gen_docs.py")


if __name__ == "__main__":
    unittest.main()
