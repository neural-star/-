"""A stale dist must be rebuilt before the normal startup can serve it."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def checkout(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("Node.js is required by the documented setup")
    (tmp_path / "scripts").mkdir()
    for name in ("dev.sh", "build-frontend.cjs"):
        shutil.copy2(ROOT / "scripts" / name, tmp_path / "scripts" / name)
    frontend = tmp_path / "frontend"
    frontend.mkdir()
    (frontend / "package.json").write_text('{"name":"fixture"}')
    (frontend / "package-lock.json").write_text('{"lockfileVersion":3}')
    (frontend / "dist").mkdir()
    (frontend / "dist" / "index.html").write_text("OLD UI")
    python = tmp_path / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text("#!/bin/sh\nexit 0\n")
    python.chmod(0o755)
    commands = tmp_path / "bin"
    commands.mkdir()
    npm = commands / "npm"
    npm.write_text("""#!/usr/bin/env python3
import json,os,pathlib,sys
with open(os.environ['COMMAND_LOG'],'a') as log: log.write(json.dumps(['npm',*sys.argv[1:]])+'\\n')
if sys.argv[1]=='ci':
    p=pathlib.Path('node_modules/.bin');p.mkdir(parents=True,exist_ok=True);(p/'vite').write_text('fixture')
else:
    if os.environ.get('FAIL_BUILD'):sys.exit(9)
    pathlib.Path('dist/index.html').write_text('NEW UI')
""")
    npm.chmod(0o755)
    uv = commands / "uv"
    uv.write_text("""#!/usr/bin/env python3
import json,os,sys
with open(os.environ['COMMAND_LOG'],'a') as log: log.write(json.dumps(['uv',*sys.argv[1:]])+'\\n')
""")
    uv.chmod(0o755)
    env = {
        **os.environ,
        "PATH": str(commands) + os.pathsep + os.environ["PATH"],
        "COMMAND_LOG": str(tmp_path / "commands.jsonl"),
        "PORT": "8099",
    }
    return tmp_path, env


def run_startup(checkout):
    root, env = checkout
    result = subprocess.run(
        ["bash", "scripts/dev.sh"], cwd=root, env=env, capture_output=True, text=True, check=False
    )
    commands = [json.loads(line) for line in (root / "commands.jsonl").read_text().splitlines()]
    return result, commands


def test_startup_rebuilds_old_dist_then_starts_local_backend(checkout):
    root, _ = checkout
    result, commands = run_startup(checkout)
    assert result.returncode == 0, result.stderr
    assert commands[0][0:2] == ["npm", "ci"]
    assert commands[1] == ["npm", "run", "build"]
    assert commands[2][0] == "uv"
    assert "--no-proxy-headers" in commands[2] and "--no-access-log" in commands[2]
    assert commands[2][-4:] == ["--host", "127.0.0.1", "--port", "8099"]
    assert (root / "frontend" / "dist" / "index.html").read_text() == "NEW UI"
    assert "http://127.0.0.1:8099" in result.stdout


def test_repeat_startup_rebuilds_without_reinstalling_unchanged_dependencies(checkout):
    root, _ = checkout
    run_startup(checkout)
    (root / "commands.jsonl").unlink()
    (root / "frontend" / "dist" / "index.html").write_text("BECAME STALE")
    result, commands = run_startup(checkout)
    assert result.returncode == 0
    assert commands[0] == ["npm", "run", "build"]
    assert all(command[:2] != ["npm", "ci"] for command in commands)
    assert (root / "frontend" / "dist" / "index.html").read_text() == "NEW UI"


def test_lock_change_reinstalls_before_build(checkout):
    root, _ = checkout
    run_startup(checkout)
    (root / "commands.jsonl").unlink()
    (root / "frontend" / "package-lock.json").write_text('{"lockfileVersion":3,"revision":2}')
    result, commands = run_startup(checkout)
    assert result.returncode == 0
    assert commands[0][:2] == ["npm", "ci"]


def test_failed_build_does_not_serve_stale_dist(checkout):
    root, env = checkout
    env["FAIL_BUILD"] = "1"
    result, commands = run_startup(checkout)
    assert result.returncode == 9
    assert not any(command[0] == "uv" for command in commands)
    assert (root / "frontend" / "dist" / "index.html").read_text() == "OLD UI"
    assert "サーバーは起動しません" in result.stderr
