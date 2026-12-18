import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app as neuro_app


def _make_response(payload: dict, status_code: int = 200) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = payload
    resp.raise_for_status.return_value = None
    return resp


class TestParseTrials(unittest.TestCase):
    def test_multi_country_preservation_and_start_date(self):
        studies = [
            {
                "protocolSection": {
                    "identificationModule": {
                        "nctId": "NCT00000001",
                        "briefTitle": "Trial One",
                        "organization": {"fullName": "Test Institute"},
                    },
                    "statusModule": {
                        "overallStatus": "RECRUITING",
                        "startDateStruct": {"date": "2022-04-15"},
                    },
                    "designModule": {
                        "phases": ["PHASE1", "PHASE2"],
                        "studyType": "INTERVENTIONAL",
                    },
                    "armsInterventionsModule": {
                        "interventions": [
                            {"name": "Mesenchymal Stem Cells"},
                            {"name": "   "},
                            {"name": None},
                            {"name": "Rehab"},
                        ]
                    },
                    "contactsLocationsModule": {
                        "locations": [
                            {"country": "United States"},
                            {"country": " Australia "},
                            {"country": "United States"},
                            {"country": ""},
                        ]
                    },
                }
            }
        ]
        records = neuro_app.parse_trials(studies)
        self.assertEqual(len(records), 1)
        rec = records[0]
        self.assertEqual(rec["countries"], ["Australia", "United States"])
        self.assertEqual(rec["country"], "Australia, United States")
        self.assertEqual(rec["interventions"], "Mesenchymal Stem Cells, Rehab")
        self.assertEqual(rec["phase"], "PHASE1|PHASE2")
        self.assertEqual(rec["start_year"], 2022)

    def test_missing_locations_and_empty_interventions(self):
        studies = [
            {
                "protocolSection": {
                    "identificationModule": {"nctId": "NCT00000002"},
                    "statusModule": {"startDateStruct": {"date": "bad-date"}},
                    "designModule": {},
                    "armsInterventionsModule": {"interventions": [{"name": "  "}]},
                    "contactsLocationsModule": {},
                }
            }
        ]
        rec = neuro_app.parse_trials(studies)[0]
        self.assertEqual(rec["countries"], [])
        self.assertEqual(rec["country"], "Not Specified")
        self.assertEqual(rec["interventions"], "N/A")
        self.assertIsNone(rec["start_year"])

    def test_explicit_null_nested_modules(self):
        studies = [
            {
                "protocolSection": {
                    "identificationModule": None,
                    "statusModule": None,
                    "designModule": None,
                    "armsInterventionsModule": None,
                    "contactsLocationsModule": None,
                }
            },
            {"protocolSection": None},
            {
                "protocolSection": {
                    "identificationModule": {"organization": None},
                    "statusModule": {"startDateStruct": None},
                    "designModule": {"phases": None},
                    "armsInterventionsModule": {"interventions": None},
                    "contactsLocationsModule": {"locations": None},
                }
            },
        ]
        records = neuro_app.parse_trials(studies)
        self.assertEqual(len(records), 3)
        for rec in records:
            self.assertEqual(rec["nct_id"], "N/A")
            self.assertEqual(rec["title"], "Untitled")
            self.assertEqual(rec["status"], "UNKNOWN")
            self.assertEqual(rec["phase"], "NA")
            self.assertEqual(rec["countries"], [])
            self.assertEqual(rec["country"], "Not Specified")
            self.assertEqual(rec["interventions"], "N/A")
            self.assertIsNone(rec["start_year"])


class TestFetchTrials(unittest.TestCase):
    def test_pagination_exhausted_not_truncated(self):
        page1 = _make_response({
            "totalCount": 2,
            "studies": [{"protocolSection": {"identificationModule": {"nctId": "NCT1"}}}],
            "nextPageToken": "tok-2",
        })
        page2 = _make_response({
            "studies": [{"protocolSection": {"identificationModule": {"nctId": "NCT2"}}}],
            "nextPageToken": None,
        })

        with patch.object(requests.Session, "get", side_effect=[page1, page2]) as mock_get:
            studies, total_count, truncated = neuro_app.fetch_trials(
                "Spinal Cord Injuries", "stem cell", page_size=1000, max_pages=2
            )

        self.assertEqual(len(studies), 2)
        self.assertEqual(total_count, 2)
        self.assertFalse(truncated)
        self.assertEqual(mock_get.call_count, 2)

        first_call = mock_get.call_args_list[0]
        self.assertEqual(first_call.kwargs["timeout"], (5, 15))
        self.assertEqual(first_call.kwargs["params"]["pageSize"], 1000)
        self.assertEqual(first_call.kwargs["params"]["countTotal"], "true")
        self.assertNotIn("pageToken", first_call.kwargs["params"])

        second_call = mock_get.call_args_list[1]
        self.assertEqual(second_call.kwargs["timeout"], (5, 15))
        self.assertEqual(second_call.kwargs["params"]["pageToken"], "tok-2")
        self.assertNotIn("countTotal", second_call.kwargs["params"])

    def test_truncated_when_next_token_remains_after_max_pages(self):
        page1 = _make_response({
            "totalCount": 2500,
            "studies": [{"protocolSection": {"identificationModule": {"nctId": "NCT1"}}}],
            "nextPageToken": "tok-2",
        })
        page2 = _make_response({
            "studies": [{"protocolSection": {"identificationModule": {"nctId": "NCT2"}}}],
            "nextPageToken": "tok-3",
        })

        with patch.object(requests.Session, "get", side_effect=[page1, page2]):
            studies, total_count, truncated = neuro_app.fetch_trials(
                "Stroke", "stem cell", max_pages=2
            )

        self.assertEqual(len(studies), 2)
        self.assertEqual(total_count, 2500)
        self.assertTrue(truncated)

    def test_deadline_stops_pagination_and_marks_truncated(self):
        page1 = _make_response({
            "totalCount": 1500,
            "studies": [{"protocolSection": {"identificationModule": {"nctId": "NCT1"}}}],
            "nextPageToken": "tok-2",
        })

        with patch.object(requests.Session, "get", return_value=page1) as mock_get, \
             patch.object(neuro_app.time, "monotonic", side_effect=[0.0, 100.0]):
            studies, total_count, truncated = neuro_app.fetch_trials(
                "Stroke", "stem cell", max_pages=2
            )

        self.assertEqual(mock_get.call_count, 1)
        self.assertEqual(len(studies), 1)
        self.assertEqual(total_count, 1500)
        self.assertTrue(truncated)


class TestGetTrialsCache(unittest.TestCase):
    def setUp(self):
        with neuro_app._cache_lock:
            neuro_app._cache.clear()

    def tearDown(self):
        with neuro_app._cache_lock:
            neuro_app._cache.clear()

    def test_normalized_keyword_cache_hit(self):
        payload = {
            "totalCount": 1,
            "studies": [{"protocolSection": {"identificationModule": {"nctId": "NCT100"}}}],
        }
        with patch.object(requests.Session, "get", return_value=_make_response(payload)) as mock_get:
            first = neuro_app.get_trials("Spinal Cord Injuries", "stem cell")
            second = neuro_app.get_trials("Spinal Cord Injuries", "  Stem   Cell ")

        self.assertEqual(mock_get.call_count, 1)
        self.assertIs(first, second)
        self.assertEqual(first["total_count"], 1)
        self.assertFalse(first["truncated"])

    def test_lru_eviction(self):
        payload = {"totalCount": 0, "studies": []}
        with patch.object(requests.Session, "get", return_value=_make_response(payload)):
            for i in range(neuro_app.MAX_CACHE_ENTRIES):
                neuro_app.get_trials("Stroke", f"kw-{i}")

            # Touch kw-0 so it moves to MRU; kw-1 becomes the oldest LRU entry.
            neuro_app.get_trials("Stroke", "kw-0")
            neuro_app.get_trials("Stroke", "kw-new")

        with neuro_app._cache_lock:
            self.assertEqual(len(neuro_app._cache), neuro_app.MAX_CACHE_ENTRIES)
            self.assertIn(("Stroke", "kw-0"), neuro_app._cache)
            self.assertNotIn(("Stroke", "kw-1"), neuro_app._cache)
            self.assertIn(("Stroke", "kw-new"), neuro_app._cache)

    def test_concurrent_reads_and_writes(self):
        def fake_get(url, params=None, timeout=None):
            term = (params or {}).get("query.term", "")
            return _make_response({
                "totalCount": 1,
                "studies": [{"protocolSection": {"identificationModule": {"nctId": f"NCT-{term}"}}}],
            })

        errors = []

        def worker(idx: int):
            try:
                for step in range(10):
                    kw = f"kw-{(idx + step) % 8}"
                    entry = neuro_app.get_trials("Stroke", kw)
                    self.assertEqual(len(entry["records"]), 1)
            except Exception as exc:  # pragma: no cover - captured for assertion
                errors.append(exc)

        with patch.object(requests.Session, "get", side_effect=fake_get):
            threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

        self.assertEqual(errors, [])


class TestRoutes(unittest.TestCase):
    def setUp(self):
        with neuro_app._cache_lock:
            neuro_app._cache.clear()
        self.client = neuro_app.app.test_client()

    def tearDown(self):
        with neuro_app._cache_lock:
            neuro_app._cache.clear()

    def test_index_route_link(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("https://khosrofar.me/", html)
        self.assertNotIn("dr.khosrofar.me", html)
        self.assertIn('id="error-banner"', html)
        self.assertIn('id="truncation-notice"', html)
        self.assertIn('<link rel="icon"', html)
        self.assertIn("data:image/svg+xml", html)
        self.assertIn('<form id="filter-form">', html)
        self.assertIn('maxlength="80"', html)
        self.assertIn('for="f-condition"', html)
        self.assertIn('for="f-keyword"', html)
        self.assertIn('<fieldset class="mb-3" id="f-status">', html)
        self.assertIn('<fieldset class="mb-3" id="f-phase">', html)
        self.assertIn("<legend ", html)
        self.assertIn('id="csv-btn" type="button" class="btn btn-outline-secondary btn-sm" disabled', html)

    def test_favicon_and_cache_config(self):
        self.assertEqual(neuro_app.app.config.get("SEND_FILE_MAX_AGE_DEFAULT"), 604800)
        resp = self.client.get("/favicon.ico")
        self.assertEqual(resp.status_code, 204)
        self.assertEqual(resp.data, b"")

    def test_static_css_contains_table_columns(self):
        css = (ROOT / "static" / "css" / "theme.css").read_text(encoding="utf-8")
        self.assertIn(".col-nct", css)
        self.assertIn(".col-title", css)

    def test_api_trials_invalid_condition(self):
        resp = self.client.get("/api/trials?condition=INVALID")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("error", resp.get_json())

    def test_api_trials_filter_semantics_and_metadata(self):
        page1 = {
            "totalCount": 1250,
            "nextPageToken": "tok-2",
            "studies": [
                {
                    "protocolSection": {
                        "identificationModule": {"nctId": "NCT1"},
                        "statusModule": {"overallStatus": "RECRUITING"},
                        "designModule": {"phases": ["PHASE1"]},
                    }
                },
            ],
        }
        page2 = {
            "nextPageToken": "tok-3",
            "studies": [
                {
                    "protocolSection": {
                        "identificationModule": {"nctId": "NCT2"},
                        "statusModule": {"overallStatus": "COMPLETED"},
                        "designModule": {"phases": ["PHASE2"]},
                    }
                },
            ],
        }
        with patch.object(
            requests.Session,
            "get",
            side_effect=[_make_response(page1), _make_response(page2)],
        ):
            # Omitted status & phase -> unfiltered
            resp_all = self.client.get("/api/trials?condition=Stroke&keyword=msc")
            self.assertEqual(resp_all.status_code, 200)
            data_all = resp_all.get_json()
            self.assertEqual(data_all["count"], 2)
            self.assertEqual(data_all["total_count"], 1250)
            self.assertTrue(data_all["truncated"])

            # Empty status= -> 0 records
            resp_empty_status = self.client.get("/api/trials?condition=Stroke&keyword=msc&status=")
            self.assertEqual(resp_empty_status.status_code, 200)
            self.assertEqual(resp_empty_status.get_json()["count"], 0)

            # Empty phase= -> 0 records
            resp_empty_phase = self.client.get("/api/trials?condition=Stroke&keyword=msc&phase=")
            self.assertEqual(resp_empty_phase.status_code, 200)
            self.assertEqual(resp_empty_phase.get_json()["count"], 0)

            # Specific status & phase -> filtered
            resp_filtered = self.client.get(
                "/api/trials?condition=Stroke&keyword=msc&status=RECRUITING&phase=PHASE1"
            )
            self.assertEqual(resp_filtered.status_code, 200)
            self.assertEqual(resp_filtered.get_json()["count"], 1)
            self.assertEqual(resp_filtered.get_json()["records"][0]["nct_id"], "NCT1")

    def test_api_trials_upstream_error_sanitized(self):
        secret_detail = "secret-internal-upstream-host-10.0.0.42"
        with patch.object(
            requests.Session,
            "get",
            side_effect=requests.ConnectionError(secret_detail),
        ):
            resp = self.client.get("/api/trials?condition=Stroke&keyword=msc")

        self.assertEqual(resp.status_code, 502)
        body = resp.get_json()
        self.assertNotIn(secret_detail, body["error"])
        self.assertIn("temporarily unavailable", body["error"])


if __name__ == "__main__":
    unittest.main()
