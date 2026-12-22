"""python3 -m unittest: no network."""
import os
import unittest
import urllib.error
from unittest import mock

os.environ.setdefault("YAHOO_APP_ID", "test")
import update


def refusal(code):
    return urllib.error.HTTPError("", code, "", None, None)


class Tests(unittest.TestCase):
    def test_refused_card_is_searched_again(self):
        with mock.patch.object(update, "search", side_effect=[refusal(429), ["hit"]]) as search, \
             mock.patch.object(update.time, "sleep") as sleep:
            self.assertEqual(update.patient_search("ルギア"), ["hit"])
        self.assertEqual(search.call_count, 2)
        sleep.assert_called_once_with(60)

    def test_other_errors_are_not_retried(self):
        with mock.patch.object(update, "search", side_effect=refusal(500)) as search:
            self.assertRaises(urllib.error.HTTPError, update.patient_search, "ルギア")
        self.assertEqual(search.call_count, 1)

    def test_grades(self):
        card = {"s": "A", "n": "001/100", "name": "ルギア"}
        hits = [{"name": f"ルギア 001/100{x}", "price": p, "seller": {"name": str(p)}}
                for x, p in (("", 100), ("", 300), (" PSA 10", 900), (" PSA10相当", 5), (" PSA8", 7))]
        self.assertEqual(update.quotes(hits, card), {"0": [100, 2], "10": [900, 1]})


if __name__ == "__main__":
    unittest.main()
