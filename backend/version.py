"""Which release this is. Home Assistant reads the number from config.yaml, so everything does."""
from pathlib import Path

import yaml

_FILE = Path(__file__).resolve().parent.parent / "homeassistant-app/config.yaml"
VERSION: str = yaml.safe_load(_FILE.read_text(encoding="utf-8"))["version"]
