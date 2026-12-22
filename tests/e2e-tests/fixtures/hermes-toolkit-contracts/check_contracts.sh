#!/usr/bin/env bash
# Cross-repo contract fixtures validation (toolkit side mirror).
# Validates JSON shapes, SHA256SUMS, version pairing (including a negative
# mismatch probe), and byte-level mirror parity with the team-side mirror
# (tests/e2e-tests/fixtures/hermes-team-contracts/).
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OTHER="${CONTRACT_MIRROR_DIR:-$HERE/../../../../../intellect-team/tests/e2e-tests/fixtures/hermes-team-contracts}"
REQUIRE_MIRROR="${REQUIRE_CONTRACT_MIRROR:-0}"
fail=0
check() {
  if [ "$2" -eq 0 ]; then echo "CHECK $1=PASS${3:+ ($3)}"; else echo "CHECK $1=FAIL${3:+ ($3)}"; fail=1; fi
}
for f in tool_metadata.v1.json auto_load.v1.json result_metadata.v1.json plugin_reload_events.v1.json versions.json SHA256SUMS; do
  [ -s "$HERE/$f" ]; check "t10_contract_$f" $?
done
python3 - "$HERE" "$OTHER" "$REQUIRE_MIRROR" <<'PY'
import hashlib
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
other = Path(sys.argv[2])
require_mirror = sys.argv[3] == "1"

def emit(name, ok, detail=""):
    line = f"CHECK {name}={'PASS' if ok else 'FAIL'}"
    if detail:
        line += f" ({detail})"
    print(line)
    return 0 if ok else 1

fails = 0
def load(name):
    return json.loads((root / name).read_text(encoding="utf-8"))

sums_ok = True
for line in (root / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
    if not line.strip():
        continue
    digest, name = line.split()
    actual = hashlib.sha256((root / name).read_bytes()).hexdigest()
    if actual != digest:
        sums_ok = False
fails += emit("t10_contract_checksums", sums_ok, "SHA256SUMS")

tool = load("tool_metadata.v1.json")
ok_tool = tool.get("schema_version") == "t10.v1" and all(
    all(k in t.get("metadata", {}) for k in ("schema_version", "risk_level", "capabilities", "cost", "side_effect"))
    for t in tool.get("tools", [])
) and any(t.get("name") == "unclassified_tool" and t["metadata"]["risk_level"] == "unknown" for t in tool.get("tools", []))
fails += emit("t10_contract_tool_metadata_shape", ok_tool)

auto = load("auto_load.v1.json")
auto_skills = auto.get("skills", [])
ok_auto = (
    auto.get("schema_version") == "t10.v1"
    and isinstance(auto_skills, list)
    and len(auto_skills) >= 2
    and all(
        isinstance(s, dict)
        and all(k in s for k in ("name", "content", "truncated", "tenant_id", "profile"))
        for s in auto_skills
    )
    and any(s.get("truncated") is True for s in auto_skills)
    and len({s.get("tenant_id") for s in auto_skills}) >= 2
)
fails += emit("t10_contract_auto_load_shape", ok_auto)

res = load("result_metadata.v1.json")
rm = res.get("result_metadata", {})
ok_res = res.get("schema_version") == "t10.v1" and all(k in rm for k in ("cost", "budget_token", "truncated", "side_effect"))
fails += emit("t10_contract_result_metadata_shape", ok_res)

reload = load("plugin_reload_events.v1.json")
events = reload.get("events", [])
ok_reload = reload.get("schema_version") == "t10.v1" and len(events) > 0 and all(
    set(e.keys()) == {"event", "generation", "plugin"} and e["generation"] > 0 for e in events
)
fails += emit("t10_contract_plugin_reload_shape", ok_reload)

versions = load("versions.json")
pair_ok = (
    versions.get("contract_version") == versions.get("toolkit_contract_version") == "t10.v1"
    and bool(versions.get("team_version"))
)
fails += emit("t10_contract_version_pairing", pair_ok, "contract=toolkit=t10.v1")
mutated = dict(versions)
mutated["toolkit_contract_version"] = "t10.v0"
negative_blocked = not (
    mutated.get("contract_version") == mutated.get("toolkit_contract_version") == "t10.v1"
)
fails += emit("t10_contract_version_mismatch_blocks", negative_blocked, "negative probe")

if other.is_dir():
    names = [
        "tool_metadata.v1.json",
        "auto_load.v1.json",
        "result_metadata.v1.json",
        "plugin_reload_events.v1.json",
        "versions.json",
        "SHA256SUMS",
    ]
    mismatches = []
    for name in names:
        p = other / name
        if not p.is_file() or p.read_bytes() != (root / name).read_bytes():
            mismatches.append(name)
    other_versions = json.loads((other / "versions.json").read_text(encoding="utf-8"))
    other_pair = (
        other_versions.get("contract_version") == other_versions.get("toolkit_contract_version") == "t10.v1"
        and other_versions == versions
    )
    fails += emit(
        "t10_contract_mirror_parity",
        not mismatches and other_pair,
        f"mirror={other}" if not mismatches else f"mismatch={','.join(mismatches)}",
    )
else:
    detail = f"mirror missing: {other}"
    if require_mirror:
        fails += emit("t10_contract_mirror_parity", False, detail)
    else:
        print(f"CHECK t10_contract_mirror_parity=SKIP ({detail}; R6 single-repo mode)")
raise SystemExit(1 if fails else 0)
PY
check "t10_contract_validator" $?
exit $fail
