"""External checkpoint of the public learning ledgers (audit 2026-12-05 P0-2): a rewritten or shortened past line
is caught against the private hash chain; first run records; no token -> not_configured, never a silent pass.
In-memory private ledger (the real hash-chain code from private_ledger.py), temp ledgers, no network."""
import json
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import forward_checkpoint as fc  # noqa: E402
import private_ledger as pl  # noqa: E402


class MemLedger(pl.PrivateGitHubLedger):
    def __init__(self):
        super().__init__("fixture/private", "token")
        self.files = {}

    def read_text(self, path):
        return (self.files[path], "sha") if path in self.files else ("", None)

    def write_text(self, path, text, sha=None, message=""):
        self.files[path] = text
        return {}


NOW = datetime(2026, 12, 7, 23, 0, tzinfo=timezone.utc)
with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    saved = (fc.ROOT, fc.STATUS)
    fc.ROOT, fc.STATUS = d, d / "status.json"
    try:
        obs = d / fc.LEDGERS[0]
        obs.parent.mkdir(parents=True)
        obs.write_text('{"a":1}\n{"b":2}\n', encoding="utf-8")
        led = MemLedger()
        # no token -> not configured, nothing recorded, never "ok"
        assert fc.main(NOW, ledger=None) == 0
        assert json.loads(fc.STATUS.read_text())["verdict"] == "not_configured"
        # first run records a checkpoint
        assert fc.main(NOW, ledger=led) == 0
        st = json.loads(fc.STATUS.read_text())
        assert st["verdict"] == "ok" and st["appended"] == 1 and st["ledgers"][fc.LEDGERS[0]]["lines"] == 2
        # appending is fine
        obs.write_text('{"a":1}\n{"b":2}\n{"c":3}\n', encoding="utf-8")
        assert fc.main(datetime(2026, 12, 8, 23, 0, tzinfo=timezone.utc), ledger=led) == 0
        # same session again is idempotent (one checkpoint per session)
        assert fc.main(datetime(2026, 12, 8, 23, 30, tzinfo=timezone.utc), ledger=led) == 0
        assert json.loads(fc.STATUS.read_text())["appended"] == 0
        # a rewritten past line (even if committed to HEAD) is caught
        obs.write_text('{"a":9}\n{"b":2}\n{"c":3}\n', encoding="utf-8")
        assert fc.main(datetime(2026, 12, 9, 23, 0, tzinfo=timezone.utc), ledger=led) == 1
        st = json.loads(fc.STATUS.read_text())
        assert st["verdict"] == "tamper_suspected" and st["problems"][0]["reason"] == "prior_lines_changed"
        # a shortened ledger is caught too
        obs.write_text('{"a":1}\n', encoding="utf-8")
        assert fc.main(datetime(2026, 12, 9, 23, 0, tzinfo=timezone.utc), ledger=led) == 1
        assert json.loads(fc.STATUS.read_text())["problems"][0]["reason"] == "shrank"
        # the private chain itself verifies and holds no public-ledger text, only counts and hashes
        rows = [json.loads(x) for x in led.files["ledger/forward_checkpoint/2026-12.jsonl"].splitlines()]
        assert pl.verify_records(rows)[0] and len(rows) == 2
        assert '"a"' not in led.files["ledger/forward_checkpoint/2026-12.jsonl"]
    finally:
        fc.ROOT, fc.STATUS = saved
print("PASS forward checkpoint: records per session, catches rewritten or shortened past lines, no silent pass")
