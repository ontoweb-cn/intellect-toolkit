"""Cross-repo contract mirror validation (checklist item 4)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
MIRROR = REPO / "tests/e2e-tests/fixtures/hermes-toolkit-contracts"
TEAM_MIRROR = REPO.parent / "intellect-team/tests/e2e-tests/fixtures/hermes-team-contracts"


def test_mirror_check_passes_and_is_byte_identical() -> None:
    assert MIRROR.is_dir()
    env = dict(os.environ)
    env["REQUIRE_CONTRACT_MIRROR"] = "1"
    env["CONTRACT_MIRROR_DIR"] = str(TEAM_MIRROR)
    proc = subprocess.run(
        ["bash", str(MIRROR / "check_contracts.sh")],
        capture_output=True,
        text=True,
        env=env,
        cwd=REPO,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "CHECK t10_contract_checksums=PASS" in proc.stdout
    assert "CHECK t10_contract_version_pairing=PASS" in proc.stdout
    assert "CHECK t10_contract_version_mismatch_blocks=PASS" in proc.stdout
    assert "CHECK t10_contract_mirror_parity=PASS" in proc.stdout
    for name in (
        "tool_metadata.v1.json",
        "auto_load.v1.json",
        "result_metadata.v1.json",
        "plugin_reload_events.v1.json",
        "versions.json",
        "SHA256SUMS",
    ):
        assert (MIRROR / name).read_bytes() == (TEAM_MIRROR / name).read_bytes(), name


def test_mirror_check_blocks_version_mismatch(tmp_path: Path) -> None:
    work = tmp_path / "mirror"
    shutil.copytree(MIRROR, work)
    versions_path = work / "versions.json"
    versions = json.loads(versions_path.read_text(encoding="utf-8"))
    versions["toolkit_contract_version"] = "t10.v0"
    versions_path.write_text(json.dumps(versions), encoding="utf-8")
    env = dict(os.environ)
    env["CONTRACT_MIRROR_DIR"] = str(tmp_path / "absent-mirror")
    proc = subprocess.run(
        ["bash", str(work / "check_contracts.sh")],
        capture_output=True,
        text=True,
        env=env,
        cwd=REPO,
        timeout=30,
    )
    assert proc.returncode != 0
    assert "CHECK t10_contract_version_pairing=FAIL" in proc.stdout
    assert "CHECK t10_contract_checksums=FAIL" in proc.stdout
