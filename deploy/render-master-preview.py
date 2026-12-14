"""Render the real master template for browser checks with synthetic API data."""
import argparse
import os
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument(
    "--output", type=Path, default=root / "test-results/master-workshop-preview.html",
)
options = parser.parse_args()
sys.path.insert(0, str(root))
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.test"

import django  # noqa: E402

django.setup()

from django.test import Client  # noqa: E402

response = Client().get("/master/", HTTP_HOST="localhost")
if response.status_code != 200:
    raise SystemExit(f"Master template returned {response.status_code}")
options.output.parent.mkdir(parents=True, exist_ok=True)
options.output.write_bytes(response.content)
print(options.output.resolve())
