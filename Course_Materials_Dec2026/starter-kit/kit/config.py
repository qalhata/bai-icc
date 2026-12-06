"""Configuration: everything that changes lives here, not in code.

Values come from config.json; any key can be overridden with an environment
variable named KIT_<KEY> (upper case), e.g. KIT_CHAT_MODEL=mistral.
"""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_config(path=None):
    cfg_path = Path(path) if path else ROOT / "config.json"
    with open(cfg_path, encoding="utf-8") as f:
        cfg = json.load(f)
    for key, value in list(cfg.items()):
        env = os.environ.get(f"KIT_{key.upper()}")
        if env is None:
            continue
        if isinstance(value, bool):
            cfg[key] = env.lower() in {"1", "true", "yes"}
        elif isinstance(value, int):
            cfg[key] = int(env)
        elif isinstance(value, float):
            cfg[key] = float(env)
        elif isinstance(value, (dict, list)):
            cfg[key] = json.loads(env)
        else:
            cfg[key] = env
    # Resolve relative paths against the kit root so it runs from any working directory.
    for key in ("chroma_path", "docs_path", "log_path", "feedback_path"):
        p = Path(cfg[key])
        cfg[key] = str(p if p.is_absolute() else ROOT / p)
    return cfg
