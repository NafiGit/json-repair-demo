import unittest

import demo
from demo import repair_json, validate


class RepairTests(unittest.TestCase):
    def check(self, text, expected, repairs):
        self.assertEqual(repair_json(text), (expected, repairs))

    def test_valid_passthrough(self):
        self.check('{"a": [1, 2]}', {"a": [1, 2]}, [])

    def test_valid_strings_that_look_broken_are_untouched(self):
        text = '{"a": "```x```, ] {b: \'c\'}"}'
        self.check(text, {"a": "```x```, ] {b: 'c'}"}, [])

    def test_fences(self):
        self.check('```json\n{"a": 1}\n```', {"a": 1}, [demo.FENCE])
        self.check('```{"a": 1}```', {"a": 1}, [demo.FENCE])

    def test_extract_span_ignores_braces_in_strings(self):
        self.check('Result: {"a": "}]"} done {x}', {"a": "}]"}, [demo.EXTRACT])

    def test_trailing_commas(self):
        self.check('{"a": [1, ",]",],}', {"a": [1, ",]"]}, [demo.TRAILING])

    def test_unquoted_keys(self):
        self.check('{a: 1, b_2: "x, c: d"}', {"a": 1, "b_2": "x, c: d"},
                   [demo.KEYS])

    def test_single_quotes(self):
        self.check("{'a': 'it's', 'b': 'say \"hi\"', 'c': 'x\\'y'}",
                   {"a": "it's", "b": 'say "hi"', "c": "x'y"}, [demo.QUOTES])

    def test_truncated(self):
        cases = {
            '{"a": [1, 2': {"a": [1, 2]},
            '{"a": "hel': {"a": "hel"},
            '{"a": 1,': {"a": 1},
            '{"a": 1, "b":': {"a": 1},
            '{"a": 1, "b': {"a": 1},
            '[true, fal': [True],
            '[1, 2.': [1],
            '["a\\': ["a"],
            '["a\\u00': ["a"],
            "['ab": ["ab"],
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.check(text, expected, [demo.CLOSE])

    def test_combined_pipeline_order(self):
        self.check("```\nok: {a: 'x',}\n```", {"a": "x"},
                   [demo.FENCE, demo.EXTRACT, demo.TRAILING, demo.KEYS,
                    demo.QUOTES])

    def test_unrepairable_raises(self):
        for text in ("", "no json here", "{this is not json", "[1}",
                     demo.CASES[-1][1]):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    repair_json(text)


class ValidateTests(unittest.TestCase):
    def test_match(self):
        self.assertEqual(validate({"a": 1, "b": 2}, {"a": int, "b": float}), [])

    def test_mismatch(self):
        self.assertEqual(
            validate({"age": "41", "n": True}, {"age": int, "n": int, "x": str}),
            ["age: expected int, got str", "n: expected int, got bool",
             "missing key: x"],
        )

    def test_non_object(self):
        self.assertEqual(validate([], {"a": int}),
                         ["expected an object, got list"])


if __name__ == "__main__":
    unittest.main()
