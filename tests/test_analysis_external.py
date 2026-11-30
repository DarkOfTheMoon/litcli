"""External citation echoes under a per-source budget.

Every request is counted before it is sent, so a dead source or an exhausted budget degrades the
run to its local rows instead of raising
the trend verdict is the ratio of the last five years
to the five before, so a single spike cannot move it.
"""
import unittest
from unittest import mock

from litcli.analysis import external

WORK = {"id": "https://openalex.org/W9", "cited_by_count": 154,
        "counts_by_year": [{"year": y, "cited_by_count": 1} for y in range(2010, 2021)]
                        + [{"year": y, "cited_by_count": 10} for y in range(2021, 2026)],
        "referenced_works": ["https://openalex.org/W1", "https://openalex.org/W2"],
        "cited_by_api_url": "https://api.openalex.org/works?filter=cites:W9&per-page=3",
        "publication_year": 2009}


def client_returning(payload, status=200, citing=None):
    first = mock.Mock(status_code=status)
    first.json.return_value = payload
    second = mock.Mock(status_code=200)
    second.json.return_value = {"results": citing if citing is not None else
                                [{"title": "A"}, {"title": "B"}, {"title": "C"}, {"title": "D"}]}
    c = mock.Mock()
    c.get.side_effect = [first, second]
    return c


class Budget(unittest.TestCase):
    def test_budget_stops_at_cap(self):
        b = external.Budget({"openalex": 1})
        self.assertTrue(b.consume("openalex"))
        self.assertFalse(b.consume("openalex"))
        self.assertTrue(b.hit_cap)

    def test_unknown_source_starts_at_its_cap(self):
        self.assertEqual(external.Budget({"s2": 2}).spent(), {})

    def test_hit_cap_stays_false_under_the_limits(self):
        b = external.Budget({"openalex": 5})
        b.consume("openalex")
        self.assertFalse(b.hit_cap)


class Trend(unittest.TestCase):
    def test_growth(self):
        up = {str(y): 10 for y in range(2021, 2026)} | {str(y): 2 for y in range(2016, 2021)}
        self.assertEqual(external.trend(up, 2026), "growth")

    def test_decay(self):
        down = {str(y): 1 for y in range(2021, 2026)} | {str(y): 10 for y in range(2016, 2021)}
        self.assertEqual(external.trend(down, 2026), "decay")

    def test_flat(self):
        steady = {str(y): 2 for y in range(2016, 2026)}
        self.assertEqual(external.trend(steady, 2026), "flat")

    def test_unknown_when_both_windows_are_zero(self):
        self.assertEqual(external.trend({}, 2026), "unknown")


class Notices(unittest.TestCase):
    """A fan-out read stays quiet by default; ``--verbose`` gets one line per failed request."""

    def test_a_non_200_is_named_for_verbose(self):
        c = client_returning({}, status=404)
        with mock.patch.object(external.transport, "client", return_value=c), \
             mock.patch.object(external, "notice") as nt:
            self.assertIsNone(external.fetch_work("10.1/x", external.Budget({"openalex": 5})))
        nt.assert_called_once()
        self.assertIn("openalex", nt.call_args.args[0])
        self.assertIn("404", nt.call_args.args[0])

    def test_a_network_error_is_named_for_verbose(self):
        c = mock.Mock()
        c.get.side_effect = OSError("down")
        with mock.patch.object(external.transport, "client", return_value=c), \
             mock.patch.object(external, "notice") as nt:
            self.assertIsNone(external.fetch_work("10.1/x", external.Budget({"openalex": 5})))
        nt.assert_called_once()
        self.assertIn("OSError", nt.call_args.args[0])

    def test_a_failed_citing_request_is_named_for_verbose(self):
        first = mock.Mock(status_code=200)
        first.json.return_value = WORK
        c = mock.Mock()
        c.get.side_effect = [first, mock.Mock(status_code=500)]
        with mock.patch.object(external.transport, "client", return_value=c), \
             mock.patch.object(external, "notice") as nt:
            external.fetch_work("10.1/x", external.Budget({"openalex": 5}))
        nt.assert_called_once()
        self.assertIn("500", nt.call_args.args[0])


class Fetch(unittest.TestCase):
    def test_fetch_work_builds_payload(self):
        with mock.patch.object(external.transport, "client", return_value=client_returning(WORK)):
            out = external.fetch_work("10.1/x", external.Budget({"openalex": 5}))
        self.assertEqual(out["cited_by"], 154)
        self.assertEqual(out["trend"], "growth")
        self.assertEqual(out["series"]["2025"], 10)
        self.assertEqual(out["refs"], ["W1", "W2"])

    def test_citing_is_trimmed_to_three_titles(self):
        with mock.patch.object(external.transport, "client", return_value=client_returning(WORK)):
            out = external.fetch_work("10.1/x", external.Budget({"openalex": 5}))
        self.assertEqual(out["citing"], ["A", "B", "C"])

    def test_capped_source_returns_none(self):
        b = external.Budget({"openalex": 0})
        self.assertIsNone(external.fetch_work("10.1/x", b))

    def test_citing_request_keeps_the_cites_filter(self):
        # httpx drops a URL's own query when ``params`` is given, so the parameter must be
        # merged into the URL itself: the real cited_by_api_url carries only the filter.
        work = dict(WORK, cited_by_api_url="https://api.openalex.org/works?filter=cites:W9")
        c = client_returning(work)
        with mock.patch.object(external.transport, "client", return_value=c):
            external.fetch_work("10.1/x", external.Budget({"openalex": 5}))
        call = c.get.call_args_list[1]
        url = call.args[0]
        self.assertIn("filter=cites%3AW9", url)   # httpx encodes the colon; OpenAlex accepts it
        self.assertIn("per-page=3", url)
        self.assertIn("select=title", url)

    def test_the_citing_request_costs_a_second_budget_unit(self):
        # ``--effort`` caps requests, and the tail labels the counter ``requests=``: the second
        # GET has to be counted or a low run sends double what it reports.
        c = client_returning(WORK)
        b = external.Budget({"openalex": 5})
        with mock.patch.object(external.transport, "client", return_value=c):
            out = external.fetch_work("10.1/x", b)
        self.assertEqual(b.spent(), {"openalex": 2})
        self.assertEqual(out["citing"], ["A", "B", "C"])

    def test_the_citing_request_is_skipped_at_the_cap(self):
        c = client_returning(WORK)
        b = external.Budget({"openalex": 1})
        with mock.patch.object(external.transport, "client", return_value=c):
            out = external.fetch_work("10.1/x", b)
        self.assertEqual(c.get.call_count, 1)
        self.assertEqual(out["citing"], [])
        self.assertTrue(b.hit_cap)

    def test_missing_citing_url_skips_the_second_request(self):
        work = {k: v for k, v in WORK.items() if k != "cited_by_api_url"}
        c = client_returning(work)
        with mock.patch.object(external.transport, "client", return_value=c):
            out = external.fetch_work("10.1/x", external.Budget({"openalex": 5}))
        self.assertEqual(c.get.call_count, 1)
        self.assertEqual(out["citing"], [])

    def test_network_error_returns_none(self):
        c = mock.Mock()
        c.get.side_effect = OSError("down")
        b = external.Budget({"openalex": 5})
        with mock.patch.object(external.transport, "client", return_value=c):
            self.assertIsNone(external.fetch_work("10.1/x", b))
        self.assertEqual(b.spent(), {"openalex": 1})

    def test_non_200_returns_none(self):
        c = client_returning({}, status=404)
        with mock.patch.object(external.transport, "client", return_value=c):
            self.assertIsNone(external.fetch_work("10.1/x", external.Budget({"openalex": 5})))


if __name__ == "__main__":
    unittest.main()
