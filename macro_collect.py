#!/usr/bin/env python3
"""macro_collect.py — 10+3 年度宏观指标采集（World Bank Indicators API）。

只使用公开、免 key 的 World Bank Indicators API。采集的年度指标与行情面板分开：
它们不是实时数据。每条观测保存经济体、指标代码、观测年份、抓取时间和原始 API 链接。
请求失败时保留上次有效数据并标为 stale；没有数据时明确留空，不插值、不补零。

用法：
  python3 macro_collect.py
  python3 macro_collect.py --out out/macro/indicators.json --start-year 2018
"""
import argparse
import hashlib
import json
import math
import os
import tempfile
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_OUT = os.path.join(HERE, "out", "macro", "indicators.json")
API_BASE = "https://api.worldbank.org/v2"
USER_AGENT = "geointel 10+3 macro surveillance (https://github.com/Greatbeing/geointel)"
COUNTRIES = {
    "BN": {"name": "文莱", "english": "Brunei Darussalam"},
    "KH": {"name": "柬埔寨", "english": "Cambodia"},
    "ID": {"name": "印度尼西亚", "english": "Indonesia"},
    "LA": {"name": "老挝", "english": "Lao PDR"},
    "MY": {"name": "马来西亚", "english": "Malaysia"},
    "MM": {"name": "缅甸", "english": "Myanmar"},
    "PH": {"name": "菲律宾", "english": "Philippines"},
    "SG": {"name": "新加坡", "english": "Singapore"},
    "TH": {"name": "泰国", "english": "Thailand"},
    "VN": {"name": "越南", "english": "Viet Nam"},
    "CN": {"name": "中国内地", "english": "China"},
    "HK": {"name": "中国香港", "english": "Hong Kong SAR, China"},
    "JP": {"name": "日本", "english": "Japan"},
    "KR": {"name": "韩国", "english": "Korea, Rep."},
}
INDICATORS = {
    "gdp_growth": {
        "code": "NY.GDP.MKTP.KD.ZG", "label": "实际 GDP 增速", "unit": "%",
        "digits": 1, "frequency": "年度",
        "definition": "GDP growth (annual %)",
        "definition_zh": "年度实际国内生产总值相对上一年的百分比变化。",
    },
    "inflation": {
        "code": "FP.CPI.TOTL.ZG", "label": "CPI 通胀", "unit": "%",
        "digits": 1, "frequency": "年度",
        "definition": "Inflation, consumer prices (annual %)",
        "definition_zh": "消费者价格指数的年度百分比变化；不是月度环比或周内通胀。",
    },
    "current_account": {
        "code": "BN.CAB.XOKA.GD.ZS", "label": "经常账户余额", "unit": "% GDP",
        "digits": 1, "frequency": "年度",
        "definition": "Current account balance (% of GDP)",
        "definition_zh": "经常账户余额占国内生产总值（GDP）的比重。",
    },
    "reserves_months": {
        "code": "FI.RES.TOTL.MO", "label": "外汇储备覆盖进口", "unit": "个月进口",
        "digits": 1, "frequency": "年度",
        "definition": "Total reserves in months of imports",
        "definition_zh": "官方外汇储备可覆盖的进口月数。",
    },
    "unemployment": {
        "code": "SL.UEM.TOTL.ZS", "label": "失业率（ILO 模型估计）", "unit": "%",
        "digits": 1, "frequency": "年度",
        "definition": "Unemployment, total (% of total labor force) (modeled ILO estimate)",
        "definition_zh": "ILO 模型估算的失业人口占劳动力比重；属于模型估算，并非当期调查值。",
    },
    "government_debt": {
        "code": "GC.DOD.TOTL.GD.ZS", "label": "中央政府债务", "unit": "% GDP",
        "digits": 1, "frequency": "年度",
        "definition": "Central government debt, total (% of GDP)",
        "definition_zh": "中央政府债务总额占国内生产总值（GDP）的比重。",
    },
}
SCHEMA_VERSION = 1

def utc_now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

def stable_json_sha256(value):
    """Hash JSON data canonically so a run can identify its exact snapshot."""
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()

def build_run_record(snapshot, start_year, end_year, run_at):
    """Build a value-free audit record; never persist response bodies or error text."""
    refresh = snapshot.get("refresh") or {}
    source_statuses = refresh.get("indicator_status") or {}
    countries = snapshot.get("countries") or {}
    metrics = {}
    allowed_fetch_status = {"ok", "partial", "failed"}
    allowed_snapshot_status = {"current", "stale", "no-data", "unavailable"}
    refresh_status = refresh.get("status")
    if refresh_status not in allowed_fetch_status:
        refresh_status = "failed"
    for key in INDICATORS:
        source_result = source_statuses.get(key) or {}
        fetch_status = source_result.get("status")
        if fetch_status not in allowed_fetch_status:
            fetch_status = "failed"
        failed_countries = source_result.get("failed_countries") or []
        country_results = {}
        counts = {"fresh": 0, "reused": 0, "missing": 0}
        for code in COUNTRIES:
            row = ((countries.get(code) or {}).get("indicators") or {}).get(key) or {}
            snapshot_status = row.get("status")
            if snapshot_status not in allowed_snapshot_status:
                snapshot_status = "unavailable"
            value_state = {"current": "fresh", "stale": "reused"}.get(
                snapshot_status, "missing")
            observations = row.get("observations") or []
            years = sorted({item.get("year") for item in observations
                            if isinstance(item, dict)
                            and isinstance(item.get("year"), int)
                            and not isinstance(item.get("year"), bool)})
            counts[value_state] += 1
            country_results[code] = {
                "value_state": value_state,
                "snapshot_status": snapshot_status,
                "observation_years": years,
            }
        metrics[key] = {
            "source_status": fetch_status,
            "failed_countries": sorted(code for code in failed_countries
                                        if code in COUNTRIES),
            "value_state_counts": counts,
            "countries": country_results,
        }

    snapshot_hash = stable_json_sha256(snapshot)
    identity = {
        "run_at": run_at,
        "snapshot_sha256": snapshot_hash,
        "requested_observation_period": {"start_year": start_year, "end_year": end_year},
    }
    return {
        "schema_version": 1,
        "run_id": stable_json_sha256(identity),
        "run_at": run_at,
        "snapshot_retrieved_at": (snapshot.get("source") or {}).get("retrieved_at"),
        "snapshot_sha256": snapshot_hash,
        "requested_observation_period": identity["requested_observation_period"],
        "refresh_status": refresh_status,
        "metrics": metrics,
    }

def append_run_record(path, record):
    """Append one compact JSON record; persistence errors are allowed to fail loudly."""
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    line = json.dumps(record, ensure_ascii=False, sort_keys=True, allow_nan=False)
    with open(path, "a", encoding="utf-8") as f:
        f.write(line + "\n")

def api_url(country, indicator, start_year=2018, end_year=None):
    end_year = end_year or date.today().year
    countries = country if isinstance(country, str) else ";".join(country)
    return (f"{API_BASE}/country/{countries}/indicator/{indicator}"
            f"?format=json&per_page=1000&date={start_year}:{end_year}")

def get_json(url, timeout=30, attempts=2):
    """Fetch JSON with a bounded wait; indicator/country fallback isolates failures."""
    last_error = None
    for attempt in range(max(1, attempts)):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                                        "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", "replace"))
        except Exception as exc:  # noqa: BLE001 - one source must not stop the whole board
            last_error = exc
            if attempt + 1 < attempts:
                time.sleep(0.3 * (attempt + 1))
    raise RuntimeError(f"World Bank API request failed: {type(last_error).__name__}: {last_error}")

def parse_payload(payload):
    """Parse v2 Indicators API JSON into {country_code: [{year, value}]}.

    Null observations are omitted; zero is a valid numeric value. Unknown countries,
    malformed years, NaN and infinity are discarded rather than coerced.
    """
    out = {}
    if not isinstance(payload, list) or len(payload) < 2 or not isinstance(payload[1], list):
        return out
    for row in payload[1]:
        if not isinstance(row, dict):
            continue
        country = row.get("country") or {}
        code = str(country.get("id") or "").upper()
        try:
            year = int(row.get("date"))
            value = float(row.get("value"))
        except (TypeError, ValueError):
            continue
        if code not in COUNTRIES or not math.isfinite(value) or year < 1900 or year > 2200:
            continue
        out.setdefault(code, []).append({"year": year, "value": value})
    for rows in out.values():
        rows.sort(key=lambda item: item["year"])
    return out

def fetch_indicator(key, spec, start_year=2018, end_year=None, fetcher=None):
    """Fetch an indicator for the 13 10+3 members plus Hong Kong SAR as a separate economy.

    The aggregate route minimizes calls. A failed aggregate request is retried as
    bounded concurrent country requests so a slow/partial API response cannot erase
    the other indicators or the previous snapshot.
    """
    fetcher = fetcher or get_json
    codes = list(COUNTRIES)
    url = api_url(codes, spec["code"], start_year, end_year)
    parsed = {}
    try:
        parsed = parse_payload(fetcher(url))
        aggregate_error = "API returned no usable observations"
    except Exception as exc:  # noqa: BLE001
        aggregate_error = f"{type(exc).__name__}: {exc}"

    missing_codes = [code for code in codes if code not in parsed]
    errors = []
    failed_countries = []
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = {
            pool.submit(fetcher, api_url(code, spec["code"], start_year, end_year)): code
            for code in missing_codes
        }
        for future in as_completed(futures):
            code = futures[future]
            try:
                rows = parse_payload(future.result()).get(code, [])
                if rows:
                    parsed[code] = rows
            except Exception as exc:  # noqa: BLE001
                failed_countries.append(code)
                errors.append(f"{code}: {type(exc).__name__}: {exc}")
    # 200 但 parsed 为空（全 null / 结构调整）同样是失败：不能报 ok，
    # 否则 refresh_status 会把「一条数据都没拿到」当成成功。
    if not parsed:
        status = "failed"
    elif errors:
        status = "partial"
    else:
        status = "ok"
    details = {"status": status, "url": url, "error": None}
    if failed_countries:
        details["failed_countries"] = sorted(failed_countries)
    if status == "failed":
        details["error"] = aggregate_error + ("; fallback: " + "; ".join(errors[:4]) if errors else "")
    elif status == "partial":
        details["partial_errors"] = errors
    return parsed, details

def load_previous(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}

def build_snapshot(fetched, indicator_status, previous=None, retrieved_at=None):
    """Merge fresh observations over a prior snapshot without losing stale values."""
    previous = previous or {}
    retrieved_at = retrieved_at or utc_now()
    old_countries = previous.get("countries") or {}
    country_rows = {}
    for code, country in COUNTRIES.items():
        old = ((old_countries.get(code) or {}).get("indicators") or {})
        indicators = {}
        for key, spec in INDICATORS.items():
            fresh_rows = (fetched.get(key) or {}).get(code) or []
            old_row = old.get(key) or {}
            query_status = (indicator_status.get(key) or {}).get("status", "failed")
            if fresh_rows:
                observations = fresh_rows
                status = "current"
                last_retrieved = retrieved_at
            elif old_row.get("observations"):
                observations = old_row["observations"]
                status = "stale"
                last_retrieved = old_row.get("retrieved_at")
            else:
                observations = []
                failed_countries = (indicator_status.get(key) or {}).get("failed_countries") or []
                status = "unavailable" if query_status == "failed" or code in failed_countries else "no-data"
                last_retrieved = None
            indicator_url = api_url(code, spec["code"])
            indicators[key] = {
                "code": spec["code"], "label": spec["label"], "unit": spec["unit"],
                "definition": spec["definition"], "definition_zh": spec["definition_zh"],
                "frequency": spec["frequency"], "digits": spec["digits"],
                "observations": observations, "status": status,
                "retrieved_at": last_retrieved, "source_url": indicator_url,
            }
        country_rows[code] = {"name": country["name"], "english": country["english"],
                              "indicators": indicators}
    succeeded = sum(1 for v in indicator_status.values()
                    if v.get("status") in ("ok", "partial"))
    failed = [key for key, value in indicator_status.items() if value.get("status") == "failed"]
    partial = [key for key, value in indicator_status.items() if value.get("status") == "partial"]
    refresh_status = "failed" if not succeeded else ("partial" if failed or partial else "ok")
    return {
        "schema_version": SCHEMA_VERSION,
        "scope": "10+3：东盟十国加中国、日本、韩国（13 个成员），另单列中国香港经济体",
        "source": {"name": "World Bank Indicators API", "url": API_BASE,
                   "retrieved_at": retrieved_at},
        "refresh": {"attempted_at": retrieved_at, "status": refresh_status,
                    "indicators_succeeded": succeeded, "indicators_total": len(INDICATORS),
                    "failed_indicators": failed, "partial_indicators": partial,
                    "indicator_status": indicator_status},
        "countries": country_rows,
        "indicators": INDICATORS,
    }

def collect_snapshot(out_path=DEFAULT_OUT, start_year=2018, end_year=None,
                     fetcher=None, retrieved_at=None, run_log_path=None):
    end_year = end_year or date.today().year
    if start_year < 1900 or end_year > 2200 or start_year > end_year:
        raise ValueError("采集年份必须满足 1900 <= start_year <= end_year <= 2200")
    run_at = retrieved_at or utc_now()
    previous = load_previous(out_path)
    fetched, statuses = {}, {}
    for key, spec in INDICATORS.items():
        rows, status = fetch_indicator(key, spec, start_year, end_year, fetcher)
        fetched[key] = rows
        statuses[key] = status
        print(f"{key}: {len(rows)} economies ({status['status']})")
    snapshot = build_snapshot(fetched, statuses, previous, retrieved_at)
    directory = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".indicators-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(snapshot, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, out_path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    if run_log_path is None:
        run_log_path = os.path.join(os.path.dirname(os.path.abspath(out_path)),
                                    "collection_runs.jsonl")
    append_run_record(run_log_path, build_run_record(snapshot, start_year, end_year, run_at))
    return snapshot

def main(argv=None):
    ap = argparse.ArgumentParser(description="Collect 10+3 annual macro indicators")
    ap.add_argument("--out", default=DEFAULT_OUT, help="snapshot JSON output path")
    ap.add_argument("--run-log", default=None,
                    help="JSONL collection run log (default: collection_runs.jsonl beside snapshot)")
    ap.add_argument("--start-year", type=int, default=2018, help="first observation year")
    ap.add_argument("--end-year", type=int, default=None, help="last observation year (default: current year)")
    args = ap.parse_args(argv)
    snapshot = collect_snapshot(args.out, args.start_year, args.end_year, run_log_path=args.run_log)
    status = snapshot["refresh"]["status"]
    print(f"Snapshot: {args.out}; refresh={status}; data source={snapshot['source']['name']}")
    return 1 if status == "failed" else 0

if __name__ == "__main__":
    raise SystemExit(main())
