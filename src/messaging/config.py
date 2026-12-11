"""The package's settings, read as Django's are: python-decouple over the environment and src/.env."""
from pathlib import Path

from decouple import AutoConfig

config = AutoConfig(search_path=Path(__file__).resolve().parent.parent)
