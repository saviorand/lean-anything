"""The loop on the selftest's fixture: bridge, record, port, diff. Needs Lean (elan)."""

import shutil
from pathlib import Path

import pytest

from lean_anything.bridge import cmd_bridge
from lean_anything.commands import cmd_diff
from lean_anything.record import cmd_record
from lean_anything.unit import Unit

FIXTURE = Path(__file__).resolve().parents[1] / "src" / "lean_anything" / "fixture"

pytestmark = [pytest.mark.lean, pytest.mark.skipif(shutil.which("lake") is None, reason="needs Lean")]


def test_bridge_record_diff(tmp_path, capsys):
    shutil.copy2(FIXTURE / "clampmod.py", tmp_path / "clampmod.py")
    assert cmd_bridge(str(tmp_path / "clampmod.py"), ["clamp", "describe"], name="clamp", project=tmp_path) == 0
    u = Unit(tmp_path / "lean-anything" / "clamp")
    assert cmd_record(u, count=40, seed=1) == 0
    assert cmd_diff(u) == 1  # stubs
    shutil.copy2(FIXTURE / "Port.lean", u.port_dir / "Port.lean")
    assert cmd_diff(u) == 0
    assert "match" in capsys.readouterr().out
