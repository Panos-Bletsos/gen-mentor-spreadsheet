import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from omegaconf import OmegaConf  # noqa: E402

from config.llm_steps import llm_settings_for  # noqa: E402

BACKEND = os.path.join(os.path.dirname(__file__), "..")

CFG = {
    "llm": {"provider": "openai", "model_name": "big", "base_url": "http://x", "reasoning_effort": "medium"},
    "llm_overrides": {
        "exercise_planner": {"reasoning_effort": "high"},
        "exercise_opening": {"model_name": "mini", "reasoning_effort": "low"},
        "tutor_chat": {"reasoning_effort": "low"},
    },
}


def test_unknown_step_uses_global():
    s = llm_settings_for(CFG, "nope")
    assert s == {"provider": "openai", "model_name": "big", "base_url": "http://x", "reasoning_effort": "medium"}
    assert llm_settings_for(CFG)["model_name"] == "big"


def test_opening_uses_mini_low():
    s = llm_settings_for(CFG, "exercise_opening")
    assert s == {"provider": "openai", "model_name": "mini", "base_url": "http://x", "reasoning_effort": "low"}


def test_planner_high():
    s = llm_settings_for(CFG, "exercise_planner")
    assert (s["model_name"], s["reasoning_effort"]) == ("big", "high")


def test_effort_only_override_keeps_requested_model():
    s = llm_settings_for(CFG, "tutor_chat", "openai", "gpt-x")
    assert (s["model_name"], s["reasoning_effort"]) == ("gpt-x", "low")


def test_override_model_beats_requested():
    s = llm_settings_for(CFG, "exercise_opening", "openai", "gpt-x")
    assert s["model_name"] == "mini"


def test_no_overrides_key():
    s = llm_settings_for({"llm": CFG["llm"]}, "exercise_planner")
    assert (s["model_name"], s["reasoning_effort"]) == ("big", "medium")


def test_dictconfig_input():
    s = llm_settings_for(OmegaConf.create(CFG), "exercise_opening")
    assert (s["model_name"], s["reasoning_effort"], s["base_url"]) == ("mini", "low", "http://x")


def test_real_config_keys_are_used_in_main():
    cfg = OmegaConf.load(os.path.join(BACKEND, "config", "main.yaml"))
    keys = set(cfg.get("llm_overrides") or {})
    assert keys
    with open(os.path.join(BACKEND, "main.py")) as f:
        used = set(re.findall(r'step="([a-z_]+)"', f.read()))
    assert keys <= used, keys - used
