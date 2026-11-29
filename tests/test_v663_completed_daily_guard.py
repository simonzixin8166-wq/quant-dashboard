import datetime, importlib.util
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("fb",ROOT/"scripts"/"fetch_and_build.py")
fb=importlib.util.module_from_spec(spec);spec.loader.exec_module(fb)

rows=[
 {"datetime":"2026-10-02","close":"11"},
 {"datetime":"2026-10-01","close":"10"},
 {"datetime":"2026-09-30","close":"9"},
]
# 14:30 UTC = 10:30 ET on Oct 2: today's candle must be excluded.
out=fb.filter_completed_us_daily_rows(rows,datetime.datetime(2026,10,2,14,30,tzinfo=datetime.timezone.utc))
assert [x["datetime"] for x in out]==["2026-10-01","2026-09-30"]
# 21:00 UTC = 17:00 ET: completed daily candle may be used.
out2=fb.filter_completed_us_daily_rows(rows,datetime.datetime(2026,10,2,21,0,tzinfo=datetime.timezone.utc))
assert out2==rows
# Weekend: do not drop the latest historical row.
out3=fb.filter_completed_us_daily_rows(rows,datetime.datetime(2026,10,3,14,30,tzinfo=datetime.timezone.utc))
assert out3==rows
print("PASS V6.6.3 completed US daily candle guard")

# #357 follow-up: Yahoo published a ^VIX bar dated Thanksgiving 2026-11-26. US cash indices must drop
# non-session bars; 24-hour markets (BTC-USD, GC=F) keep them.
import io, json
def _ts(day):
    return int(datetime.datetime(2026, 11, day, 14, 30, tzinfo=datetime.timezone.utc).timestamp())
_payload = {"chart": {"result": [{"timestamp": [_ts(25), _ts(26), _ts(27), _ts(28)],
    "indicators": {"quote": [{"close": [28.29, 26.8, 23.81, 23.5], "high": [29, 27, 24, 24],
                              "low": [27, 26, 23, 23], "open": [28, 27, 24, 23.6]}]}}]}}
class _Resp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): return False
_orig = fb.urllib.request.urlopen
fb.urllib.request.urlopen = lambda req, timeout=15: _Resp(json.dumps(_payload).encode())
try:
    vix = fb.fetch_yahoo_index("%5EVIX", range_="1mo")
    assert [r["datetime"] for r in vix] == ["2026-11-27", "2026-11-25"], vix
    assert abs(float(vix[0]["close"]) - 23.81) < 1e-9
    btc = fb.fetch_yahoo_index("BTC-USD", range_="1mo")
    assert [r["datetime"] for r in btc] == ["2026-11-28", "2026-11-27", "2026-11-26", "2026-11-25"], btc
finally:
    fb.urllib.request.urlopen = _orig
assert [r["datetime"] for r in fb.drop_non_session_rows([{"datetime": "2026-12-25"}, {"datetime": "2026-12-24"}])] == ["2026-12-24"]
print("PASS non-session index bars dropped (^VIX Thanksgiving 2026-11-26), 24-hour markets kept")
