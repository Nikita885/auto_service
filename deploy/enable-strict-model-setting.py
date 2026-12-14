"""Add an opt-in flag without replacing the server's local settings file."""
from pathlib import Path

path = Path("/opt/auto_service/config/settings/base.py")
source = path.read_text(encoding="utf-8")
if 'GARAGE["ONEC_MODELS_ONLY"]' not in source:
    source += '\nGARAGE["ONEC_MODELS_ONLY"] = env.bool("GARAGE_ONEC_MODELS_ONLY", default=False)\n'
    path.write_text(source, encoding="utf-8")
print("Strict model setting available; the live website default is unchanged")
