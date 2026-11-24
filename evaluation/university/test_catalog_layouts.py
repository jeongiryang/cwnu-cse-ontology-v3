import unittest

from curriculum.university_graph import contents


class CourseCatalogLayouts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pages = {page["page"]: page for page in contents()[0]}

    def test_regular_course_fields_from_printed_grid(self):
        examples = [
            (93, "FRA0165", "이야기프랑스어", "Introductory French", 3, "1", "1"),
            (273, "ELA1129", "졸업논문", "Graduation Thesis", 0, "4", "2"),
            (360, "CIA1131", "표준현장실습3", "Co-op3", 6, "3.4", "하계 동계"),
        ]
        for page, code, *expected in examples:
            with self.subTest(page=page, code=code):
                courses = [row for row in self.pages[page]["units"]
                           if row["kind"] == "교과목" and row["code"] == code]
                self.assertEqual(len(courses), 1)
                self.assertEqual([courses[0][k] for k in ("name", "english", "credits", "year", "term")], expected)

    def test_old_evidence_addresses_survive_without_truncated_course_identifiers(self):
        for page in self.pages.values():
            retired = set(page.get("retired_course_rows", ()))
            if retired:
                original = {row["id"]: row for row in page["units"] if row["id"] in retired}
                self.assertEqual(set(original), retired)
                for row in original.values():
                    self.assertEqual(row["kind"], "표행")
                    self.assertNotIn("code", row)
                    self.assertTrue(row["text"])
        self.assertFalse(any(row.get("code") == "FRA016" for row in self.pages[93]["units"]))

    def test_credit_hour_and_week_columns_keep_their_printed_units(self):
        for page,code,values in [(278,"PMA0001",(3,3,0,None)),(374,"AIA1003",(0,0,0,None)),(95,"FRA0157",(3,0,None,4))]:
            with self.subTest(page=page,code=code):
                row,=[r for r in self.pages[page]["units"] if r.get("code")==code]
                self.assertEqual(tuple(row.get(k) for k in ("credits","theory_hours","practical_hours","practical_weeks")),values)


if __name__ == "__main__":
    unittest.main()
