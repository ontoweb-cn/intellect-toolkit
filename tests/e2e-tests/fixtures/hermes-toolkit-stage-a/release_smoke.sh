#!/usr/bin/env bash
# Stage A release smoke: wheel build, isolated venv install, import, MCP stdio
# handshake and version pairing against intellect-team.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../../../.." && pwd)"
TEAM_ROOT="${TEAM_ROOT:-$(cd "$ROOT/../intellect-team" 2>/dev/null && pwd || true)}"
RESULT_DIR="$ROOT/tests/e2e-tests/results/hermes-toolkit-stage-a"
mkdir -p "$RESULT_DIR"
LOG="$RESULT_DIR/release-smoke.log"
: > "$LOG"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/e2e-toolkit-release-smoke-XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

checks=0
fails=0
check() {
  local name="$1"; shift
  if "$@" >> "$LOG" 2>&1; then
    echo "CHECK $name=PASS" | tee -a "$LOG"
    checks=$((checks + 1))
  else
    echo "CHECK $name=FAIL" | tee -a "$LOG"
    checks=$((checks + 1)); fails=$((fails + 1))
  fi
}

echo "=== Stage A release smoke $(date -u +%FT%TZ) ===" | tee -a "$LOG"
cd "$ROOT" || exit 1
HAD_REPO_LOCK=0
[ -e "$ROOT/uv.lock" ] && HAD_REPO_LOCK=1
# Build from a temporary copy so uv build cannot mutate the working tree.
mkdir -p "$TMP/src"
if command -v rsync >/dev/null 2>&1; then
  rsync -a --exclude .git --exclude .venv --exclude dist --exclude __pycache__ --exclude uv.lock "$ROOT/" "$TMP/src/" >> "$LOG" 2>&1
else
  cp -R "$ROOT/." "$TMP/src/" >> "$LOG" 2>&1
fi
check release_temp_copy [ $? -eq 0 ]
cd "$TMP/src" || exit 1

# 1. Build wheel into isolated temp dir.
uv build --wheel --out-dir "$TMP/dist" >> "$LOG" 2>&1
build_rc=$?
[ "$build_rc" -eq 0 ]
check release_wheel_build [ "$build_rc" -eq 0 ]
WHL="$(ls "$TMP"/dist/intellect_toolkit-*.whl 2>/dev/null | head -1)"
if [ -z "$WHL" ]; then
  echo "CHECK release_wheel_exists=FAIL" | tee -a "$LOG"
  exit 1
fi
echo "CHECK release_wheel_exists=PASS" | tee -a "$LOG"

# 2. Wheel contents: core packages + plugin manifests.
python3 - "$WHL" >> "$LOG" 2>&1 <<'PY'
import sys, zipfile
whl = sys.argv[1]
with zipfile.ZipFile(whl) as z:
    names = z.namelist()
    pkg = [n for n in names if n.startswith(("tools/", "intellect_toolkit/", "python_tool_server/"))]
    plug = [n for n in names if n.endswith("plugin.yaml")]
    assert any(n == "python_tool_server/server.py" for n in names), "server.py missing"
    assert any(n.endswith("tools/registry.py") for n in names), "registry.py missing"
    assert len(plug) >= 11, f"plugin manifests missing: {len(plug)}"
    print(f"wheel_files={len(names)} pkg_files={len(pkg)} plugin_yaml={len(plug)}")
PY
check release_wheel_contents [ $? -eq 0 ]

# 3. Isolated venv install (no repo checkout on sys.path).
uv venv --python 3.13 "$TMP/venv" >> "$LOG" 2>&1
check release_venv_create [ $? -eq 0 ]
uv pip install --python "$TMP/venv/bin/python" "$WHL" >> "$LOG" 2>&1
check release_wheel_install [ $? -eq 0 ]

# 4. Import from clean cwd without PYTHONPATH.
(
  cd "$TMP" || exit 1
  env -u PYTHONPATH INTELLECT_HOME="$TMP/home" "$TMP/venv/bin/python" - <<'PY'
import sys
from pathlib import Path
from tools.registry import discover_builtin_tools, registry
discover_builtin_tools()
assert len(registry._tools) >= 75, len(registry._tools)
desc = registry.describe_tools(toolset="terminal")
assert any(t["name"] == "terminal" and t["risk_level"] == "high" for t in desc["tools"])
import intellect_toolkit
from intellect_toolkit.plugin_validate import validate_plugin_dir
pkg_root = Path(intellect_toolkit.__file__).resolve().parent.parent
plugin_root = pkg_root / "plugins"
plugin_dirs = sorted({p.parent for p in plugin_root.rglob("plugin.yaml")})
assert len(plugin_dirs) >= 11, len(plugin_dirs)
for d in plugin_dirs:
    manifest, errs = validate_plugin_dir(d, root=plugin_root, source_default="bundled")
    assert not errs and manifest and manifest["schema_version"] == 2, (d, errs)
import python_tool_server.server as srv
assert hasattr(srv, "MCPToolServer")
print("import_ok tools=", len(registry._tools), "plugins_valid=", len(plugin_dirs))
PY
) >> "$LOG" 2>&1
import_rc=$?
check release_wheel_import [ "$import_rc" -eq 0 ]
check release_wheel_bundled_plugins_valid [ "$import_rc" -eq 0 ]

# 5. Real MCP stdio handshake from installed wheel.
(
  cd "$TMP" || exit 1
  env -u PYTHONPATH INTELLECT_HOME="$TMP/home" "$TMP/venv/bin/python" - "$TMP/venv/bin/python" <<'PY'
import json, os, subprocess, sys
py = sys.argv[1]
proc = subprocess.Popen(
    [py, "-m", "python_tool_server", "--expose-all"],
    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1,
    cwd=os.getcwd(),
)
def send(m):
    proc.stdin.write(json.dumps(m) + "\n"); proc.stdin.flush()
def recv(i):
    while True:
        line = proc.stdout.readline()
        if not line:
            raise RuntimeError("server closed")
        msg = json.loads(line)
        if msg.get("id") == i:
            return msg["result"] if "result" in msg else (_ for _ in ()).throw(RuntimeError(str(msg)))
send({"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"stage-a-smoke","version":"1"}}})
init = recv(1)
assert init["serverInfo"]["name"] == "intellect-tools"
send({"jsonrpc":"2.0","method":"notifications/initialized"})
send({"jsonrpc":"2.0","id":2,"method":"tools/list"})
tools = recv(2)["tools"]
names = {t["name"] for t in tools}
assert {"terminal", "describe_tools", "resolve_auto_load_skills"} <= names, sorted(names)[:10]
term = next(t for t in tools if t["name"] == "terminal")
assert term["_meta"]["intellect"]["risk_level"] == "high"
print("handshake_ok tools=", len(tools))
try: proc.stdin.close()
except Exception: pass
proc.wait(timeout=10)
PY
) >> "$LOG" 2>&1
check release_mcp_stdio_handshake [ $? -eq 0 ]

# 6. Version pairing gate: toolkit wheel + team Cargo version both in >=0.8.20,<0.9.
python3 - "$ROOT/pyproject.toml" "$TEAM_ROOT/Cargo.toml" >> "$LOG" 2>&1 <<'PY'
import re, sys
from pathlib import Path
tp = Path(sys.argv[1]).read_text(encoding="utf-8")
tk_ver = re.search(r'^version\s*=\s*"([^"]+)"', tp, re.M).group(1)
team_toml = Path(sys.argv[2])
team_ver = re.search(r'^version\s*=\s*"([^"]+)"', team_toml.read_text(encoding="utf-8"), re.M).group(1)
def nums(v):
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)", v)
    return tuple(int(x) for x in m.groups()) if m else None
tv, tm = nums(tk_ver), nums(team_ver)
assert tv and tm, (tk_ver, team_ver)
assert (0, 8, 20) <= tv < (0, 9, 0), f"toolkit {tk_ver} outside >=0.8.20,<0.9"
assert (0, 8, 20) <= tm < (0, 9, 0), f"team {team_ver} outside >=0.8.20,<0.9"
print(f"version_pairing toolkit={tk_ver} team={team_ver} range=>=0.8.20,<0.9 OK")
PY
check release_version_pairing [ $? -eq 0 ]

# 7. No working-tree mutation (uv.lock must not appear in repo root).
if [ "$HAD_REPO_LOCK" -eq 0 ]; then
  [ ! -e "$ROOT/uv.lock" ]; repo_clean_rc=$?
  check release_no_repo_mutation [ "$repo_clean_rc" -eq 0 ]
fi

echo "RELEASE_SMOKE_SUMMARY checks=$checks fails=$fails" | tee -a "$LOG"
exit $fails
