import unittest

from curriculum.university_query import other_major_recognition, requested_course_fields


class CourseFieldCoverage(unittest.TestCase):
    def test_hour_and_placement_requests_preserve_both_columns(self):
        for text, expected in (
            ("이론수업과실습수업비중", {"theory_hours", "practical_hours"}),
            ("언제들으면되는지와수업단위", {"year", "term", "credits"}),
        ):
            with self.subTest(text=text):
                self.assertTrue(expected.issubset(requested_course_fields(text, [])))

    def test_home_major_recognition_needs_its_own_evidence(self):
        self.assertTrue(other_major_recognition("그 표가 타 학과의 주전공 필수 인정까지 보장하나요?"))
        self.assertFalse(other_major_recognition("우리 학과 개설 과목의 학점이 얼마죠?"))
