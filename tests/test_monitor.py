import unittest

from monitor import (
    compare_rows,
    filter_rows_by_monitor_period,
    normalize_date,
    normalize_time,
    parse_session,
    session_key,
)


class ParsingTests(unittest.TestCase):
    def test_normalize_date(self):
        self.assertEqual(normalize_date("8/10/26"), "08/10/2026")
        self.assertEqual(normalize_date("30/09/2026"), "30/09/2026")
        self.assertIsNone(normalize_date("31/02/2026"))

    def test_normalize_time(self):
        self.assertEqual(normalize_time("9:15"), "09:15")
        self.assertEqual(normalize_time("14.15"), "14:15")
        self.assertIsNone(normalize_time("27:30"))

    def test_parse_session(self):
        row = parse_session([
            "Esame Mediatori Immobiliari 08/10/'26 Mattina",
            "08/10/2026",
            "09:15",
            "Milano, Via Meravigli 9/B",
            "In presenza",
            "2/10",
        ])
        self.assertIsNotNone(row)
        self.assertEqual(row["data"], "08/10/2026")
        self.assertEqual(row["ora"], "09:15")
        self.assertEqual(row["liberi"], 2)
        self.assertEqual(row["totali"], 10)
        self.assertEqual(session_key(row), "08/10/2026|09:15")


class PeriodFilterTests(unittest.TestCase):
    def test_keeps_only_sessions_in_fixed_period_including_boundaries(self):
        rows = {
            "22/12/2026|09:00": {"data": "22/12/2026", "ora": "09:00"},
            "23/12/2026|09:00": {"data": "23/12/2026", "ora": "09:00"},
            "31/12/2026|09:00": {"data": "31/12/2026", "ora": "09:00"},
            "06/01/2027|09:00": {"data": "06/01/2027", "ora": "09:00"},
            "07/01/2027|09:00": {"data": "07/01/2027", "ora": "09:00"},
        }
        filtered = filter_rows_by_monitor_period(rows)
        self.assertEqual(
            set(filtered),
            {"23/12/2026|09:00", "31/12/2026|09:00", "06/01/2027|09:00"},
        )


class DiffTests(unittest.TestCase):
    def test_detects_new_removed_seats_and_metadata(self):
        old = {
            "01/01/2027|09:15": {
                "data": "01/01/2027", "ora": "09:15", "label": "Sessione A",
                "luogo": "Milano", "liberi": 0, "totali": 10,
            },
            "02/01/2027|09:15": {
                "data": "02/01/2027", "ora": "09:15", "label": "Sessione B",
                "luogo": "Milano", "liberi": 3, "totali": 10,
            },
            "03/01/2027|09:15": {
                "data": "03/01/2027", "ora": "09:15", "label": "Sessione C",
                "luogo": "Milano", "liberi": 1, "totali": 10,
            },
        }
        new = {
            "01/01/2027|09:15": {
                "data": "01/01/2027", "ora": "09:15", "label": "Sessione A aggiornata",
                "luogo": "Milano", "liberi": 2, "totali": 10,
            },
            "02/01/2027|09:15": {
                "data": "02/01/2027", "ora": "09:15", "label": "Sessione B",
                "luogo": "Milano", "liberi": 1, "totali": 10,
            },
            "04/01/2027|09:15": {
                "data": "04/01/2027", "ora": "09:15", "label": "Sessione D",
                "luogo": "Milano", "liberi": 4, "totali": 10,
            },
        }
        changes = compare_rows(old, new)
        self.assertEqual(len(changes["added"]), 1)
        self.assertEqual(len(changes["removed"]), 1)
        self.assertEqual(len(changes["seats_up"]), 1)
        self.assertEqual(len(changes["seats_down"]), 1)
        self.assertEqual(len(changes["metadata"]), 1)


if __name__ == "__main__":
    unittest.main()
