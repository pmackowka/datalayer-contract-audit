# ruff: disable[E501]
# Komendy:
# Wersja pakietu odczytana z Pythona
#   cd ~/Documents/dev/datalayer-contract-audit && uv run python -c "import datalayer_audit as d; print(d.__version__)"
# Z którego folderu Python ładuje pakiet; ma być `src/`
#   cd ~/Documents/dev/datalayer-contract-audit && uv run python -c "import datalayer_audit as d; print(d.__file__)"
# Test, że pakiet się importuje
#   cd ~/Documents/dev/datalayer-contract-audit && uv run pytest tests/test_smoke.py::test_package_is_importable
# Nazwa i wersja z `pyproject.toml`
#   cd ~/Documents/dev/datalayer-contract-audit && uv version
# ruff: enable[E501]
"""Audyt kontraktu dataLayer na pmdata.pl: przechwycenie pushy i walidacja pydantic."""

from importlib.metadata import version

__version__ = version("datalayer-audit")
