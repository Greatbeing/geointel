"""Offline tests for reproducible, value-free macro collection run records."""
import hashlib
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import macro_collect


class MacroCollectionRunRecordTest(unittest.TestCase):
    def test_collection_appends_statuses_and_snapshot_identity_without_response_data(self):
        run_at = "2026-12-11T00:00:00Z"
        with tempfile.TemporaryDirectory() as directory:
            snapshot_path = os.path.join(directory, "indicators.json")
            run_log_path = os.path.join(directory, "collection_runs.jsonl")
            previous = {"countries": {"ID": {"indicators": {
                "inflation": {"observations": [{"year": 2023, "value": 3.2}],
                              "retrieved_at": "2026-01-01T00:00:00Z"}}}}}
            with open(snapshot_path, "w", encoding="utf-8") as f:
                json.dump(previous, f)

            def fake_fetch(url):
                path = url.split("/country/", 1)[1].split("/indicator/", 1)[0]
                indicator_code = url.split("/indicator/", 1)[1].split("?", 1)[0]
                if indicator_code == "FP.CPI.TOTL.ZG":
                    raise RuntimeError("PRIVATE RESPONSE BODY MUST NOT BE LOGGED")
                codes = path.split(";")
                return [{"page": 1}, [
                    {"country": {"id": code}, "date": "2024", "value": 5.0}
                    for code in codes
                ]]

            with redirect_stdout(StringIO()):
                snapshot = macro_collect.collect_snapshot(
                    snapshot_path, 2020, 2024, fetcher=fake_fetch,
                    retrieved_at=run_at, run_log_path=run_log_path)

            with open(run_log_path, encoding="utf-8") as f:
                lines = f.readlines()
            self.assertEqual(len(lines), 1)
            record = json.loads(lines[0])
            with open(snapshot_path, encoding="utf-8") as f:
                saved_snapshot = json.load(f)
            expected_hash = hashlib.sha256(json.dumps(
                saved_snapshot, ensure_ascii=False, sort_keys=True,
                separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()

            self.assertEqual(record["run_at"], run_at)
            self.assertEqual(record["snapshot_sha256"], expected_hash)
            self.assertEqual(record["requested_observation_period"],
                             {"start_year": 2020, "end_year": 2024})
            self.assertEqual(record["refresh_status"], "partial")
            self.assertEqual(record["metrics"]["gdp_growth"]["source_status"], "ok")
            self.assertEqual(record["metrics"]["gdp_growth"]["countries"]["ID"], {
                "value_state": "fresh", "snapshot_status": "current",
                "observation_years": [2024],
            })

            inflation = record["metrics"]["inflation"]
            self.assertEqual(inflation["source_status"], "failed")
            self.assertEqual(inflation["failed_countries"], sorted(macro_collect.COUNTRIES))
            self.assertEqual(inflation["countries"]["ID"], {
                "value_state": "reused", "snapshot_status": "stale",
                "observation_years": [2023],
            })
            self.assertEqual(inflation["countries"]["JP"]["value_state"], "missing")
            self.assertEqual(inflation["countries"]["JP"]["observation_years"], [])
            self.assertEqual(inflation["value_state_counts"], {
                "fresh": 0, "reused": 1, "missing": 13,
            })
            self.assertEqual(record["run_id"], macro_collect.build_run_record(
                snapshot, 2020, 2024, run_at)["run_id"])
            self.assertNotIn("PRIVATE RESPONSE BODY MUST NOT BE LOGGED", lines[0])
            self.assertNotIn('"value"', lines[0])
            self.assertNotIn("error", record["metrics"]["inflation"])

    def test_absent_metric_status_defaults_to_failure_not_success(self):
        record = macro_collect.build_run_record(
            {"refresh": {}, "source": {}, "countries": {}},
            2018, 2026, "2026-12-11T00:00:00Z")
        self.assertEqual(record["refresh_status"], "failed")
        self.assertTrue(all(metric["source_status"] == "failed"
                            for metric in record["metrics"].values()))
        self.assertTrue(all(metric["value_state_counts"] == {
            "fresh": 0, "reused": 0, "missing": len(macro_collect.COUNTRIES),
        } for metric in record["metrics"].values()))


if __name__ == "__main__":
    unittest.main()
