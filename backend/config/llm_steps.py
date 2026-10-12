"""Pick the LLM settings for one step: step override > requested (frontend) > global `llm`."""

from __future__ import annotations

from omegaconf import DictConfig, OmegaConf


def llm_settings_for(cfg, step=None, requested_provider=None, requested_model=None) -> dict:
    """Return {provider, model_name, base_url, reasoning_effort} for one step."""
    if isinstance(cfg, DictConfig):
        cfg = OmegaConf.to_container(cfg, resolve=True)
    base = cfg.get("llm") or {}
    over = (cfg.get("llm_overrides") or {}).get(step) or {}
    return {
        "provider": over.get("provider") or requested_provider or base.get("provider"),
        "model_name": over.get("model_name") or requested_model or base.get("model_name"),
        "base_url": over.get("base_url") or base.get("base_url"),
        "reasoning_effort": over.get("reasoning_effort") or base.get("reasoning_effort"),
    }
