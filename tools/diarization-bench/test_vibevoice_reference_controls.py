import unittest

from vibevoice_offline import native_context, strict_transcript


class ReferenceControlsTest(unittest.TestCase):
    def test_exact_native_context_and_language_composition(self):
        self.assertEqual(native_context("literal <|box_start|> café", "en"),
                         "literal <|box_start|> café\nSpoken language hint: en")
        self.assertEqual(native_context("", "fr"), "Spoken language hint: fr")
        self.assertEqual(native_context("same", ""), "same")

    def test_native_byte_and_composed_bounds(self):
        for context, language in [("", "é" * 33), ("x" * 16384, "en"), ("", "en\nextra")]:
            with self.subTest(context_length=len(context), language=language):
                with self.assertRaises(ValueError):
                    native_context(context, language)

    def test_duplicate_end_cannot_qualify_as_strict_json(self):
        with self.assertRaisesRegex(ValueError, "duplicate native JSON key: End"):
            strict_transcript('[{"Start":10,"End":10,"End":12.74,"Speaker":0,"Content":"retained raw"}]')

    def test_nonfinite_constant_cannot_qualify(self):
        with self.assertRaisesRegex(ValueError, "non-finite"):
            strict_transcript('[{"Start":NaN,"End":1,"Content":"raw"}]')

    def test_complete_native_records_preserve_overlap_and_events(self):
        rows = strict_transcript('[{"Start":0,"End":2,"Speaker":0,"Content":"hello"},'
                                 '{"Start":1,"End":3,"Speaker":1,"Content":"yes"},'
                                 '{"Start":3,"End":4,"Content":"[Footsteps]"}]')
        self.assertEqual(rows[1]["Start"], 1)
        self.assertEqual(rows[2]["Content"], "[Footsteps]")
        self.assertNotIn("Speaker", rows[2])


if __name__ == "__main__":
    unittest.main()
