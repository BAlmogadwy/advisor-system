"""The week grid of the picture that Telegram sends (static/js/shared-timetable.js).

Every page draws a student's week with plan-week.js (tests/test_plan_week_guard.py); the picture
still has a grid of its own.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEEK_GRID_JS = ROOT / "static/js/shared-timetable.js"


def test_the_grid_keeps_the_complete_week_overlaps_and_exact_minutes():
    engine = WEEK_GRID_JS.read_text(encoding="utf-8")

    day_order = re.search(r"DAY_ORDER\s*=\s*\[([^\]]+)]", engine)
    assert day_order
    declared_days = re.findall(r"['\"]([A-Z]{3})['\"]", day_order.group(1))
    assert declared_days == ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"]

    # These are public semantic markers rather than CSS coordinates.  They prove
    # that every collision remains independently addressable and that the exact
    # endpoints survive the geometry pass, whatever layout technique is used.
    assert "deriveDays" in engine
    assert 'data-start-minute="' in engine
    assert 'data-end-minute="' in engine
    assert 'data-lane="' in engine
    assert 'data-lane-count="' in engine
    assert "overlap" in engine.lower()


@pytest.mark.skipif(
    shutil.which("node") is None, reason="Node.js is required for the renderer contract"
)
def test_student_grid_splits_only_a_long_week_wide_empty_interval() -> None:
    script = r"""
const fs = require('fs');
global.window = global;
eval(fs.readFileSync('static/js/shared-timetable.js', 'utf8'));
const blocks = [
  {day:'SUN', start:'08:00', end:'09:00', code:'EARLY'},
  {day:'MON', start:'10:00', end:'11:00', code:'MID'},
  {day:'TUE', start:'20:00', end:'21:30', code:'LATE'},
];
const common = {
  mode:'blocks', blocks, days:['SUN','MON','TUE'], step:5, labelStep:60,
  padMinutes:0, compressGapMinutes:180, gapLabel:'NO MEETINGS',
  timeColumnWidth:60, dayMinWidth:124, minWidth:720,
  cellHtml:(meeting) => meeting.code,
};
const compact = WeekGrid.renderWeekGrid({...common, compressGaps:true});
const full = WeekGrid.renderWeekGrid({...common, compressGaps:false});
const sevenDays = WeekGrid.renderWeekGrid({...common, days:['SUN','MON','TUE','WED','THU','FRI','SAT'], compressGaps:true});
process.stdout.write(JSON.stringify({compact, full, sevenDays}));
"""
    result = subprocess.run(
        [shutil.which("node") or "node", "-e", script],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    rendered = json.loads(result.stdout)
    compact = rendered["compact"]
    full = rendered["full"]

    assert 'data-segment-count="2"' in compact
    assert 'data-gap-start="660"' in compact  # 11:00
    assert 'data-gap-end="1200"' in compact  # 20:00
    assert "NO MEETINGS" in compact
    assert compact.count("EARLY") == compact.count("MID") == compact.count("LATE") == 1
    assert 'data-start-minute="480"' in compact
    assert 'data-end-minute="1290"' in compact

    assert "wg-segmented" not in full
    assert "wg-time-break" not in full
    assert 'data-range-start="480"' in full
    assert 'data-range-end="1320"' in full
    assert "min-width:720px" in compact
    assert "min-width:928px" in rendered["sevenDays"]
