"""USER_DATA_DIR moves every frontend data file; unset or empty keeps frontend/user_data."""
import ast
import json
import os
import subprocess
import sys
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[1]


def _paths(env_value):
    """Run a fresh interpreter in frontend/ and print the three resolved paths as JSON."""
    code = ("import json, config, utils.state as s, utils.event_log as e;"
            "print(json.dumps([str(config.user_data_dir), str(s._get_data_store_path()), str(e.LOG_PATH)]))")
    env = {k: v for k, v in os.environ.items() if k != "USER_DATA_DIR"}
    if env_value is not None:
        env["USER_DATA_DIR"] = env_value
    out = subprocess.run([sys.executable, "-c", code], cwd=FRONTEND, env=env, capture_output=True, text=True, check=True)
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_default_is_frontend_user_data():
    ud, store, log = _paths(None)
    assert ud == str(FRONTEND / "user_data")
    assert store == str(FRONTEND / "user_data" / "data_store.json")
    assert log == str(FRONTEND / "user_data" / "events.jsonl")


def test_env_moves_every_file(tmp_path):
    ud, store, log = _paths(str(tmp_path / "p921" / "frontend"))
    assert ud == str((tmp_path / "p921" / "frontend").resolve())
    assert store == ud + "/data_store.json" and log == ud + "/events.jsonl"


def test_relative_env_becomes_absolute(tmp_path):
    ud, _, _ = _paths("some/rel")
    assert ud == str((FRONTEND / "some" / "rel").resolve())


def test_empty_env_means_default():
    assert _paths("")[0] == str(FRONTEND / "user_data")


def test_no_user_data_literal_left_in_app_code():
    """Every app path goes through config.user_data_dir; only config.py may name the folder."""
    bad = []
    for p in FRONTEND.rglob("*.py"):
        rel = p.relative_to(FRONTEND)
        if rel.parts[0] in (".venv", "tests") or rel == Path("config.py"):
            continue
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and node.value == "user_data":
                bad.append(f"{rel}:{node.lineno}")
    assert bad == []
