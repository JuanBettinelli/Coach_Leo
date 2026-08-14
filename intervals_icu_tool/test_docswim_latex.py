import unittest

import import_docswim_latex as importer


class DocSwimLatexTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plans = importer.parse_latex(importer.DEFAULT_SOURCE)

    def test_full_authorized_export_is_parsed(self):
        self.assertEqual(180, len(self.plans))
        self.assertEqual(180, len({plan.source_id for plan in self.plans}))

    def test_pool_variants_have_stable_ids_names_and_directives(self):
        plan = next(item for item in self.plans if item.source_id == "docswim-186")
        long_course = importer.make_workout(plan, 50)
        short_course = importer.make_workout(plan, 25)
        self.assertEqual("docswim-186", long_course["id"])
        self.assertEqual("docswim-186-25m", short_course["id"])
        self.assertTrue(long_course["name"].endswith(", 50m"))
        self.assertTrue(short_course["name"].endswith(", 25m"))
        self.assertTrue(long_course["description"].startswith("pool length: 50m"))
        self.assertTrue(short_course["description"].startswith("pool length: 25m"))
        self.assertEqual(2000, plan.generated_distance)
        self.assertEqual("structured_owner_authorized", short_course["content_status"])

    def test_subdistances_do_not_conflict_with_step_distance_parser(self):
        plan = next(item for item in self.plans if item.source_id == "docswim-186")
        description = importer.make_workout(plan, 25)["description"]
        self.assertIn("15‑m Beine + 20‑m TÜ", description)
        self.assertIn("50 meters drill", description)
        self.assertNotIn("15m Beine", description)


if __name__ == "__main__":
    unittest.main()
