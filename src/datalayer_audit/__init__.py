# Komendy (skopiuj linię bez #):
#   cd ~/Documents/dev/datalayer-contract-audit
# Wersja pakietu
#   uv run python -c "import datalayer_audit as d; print(d.__version__)"
# Test importu
#   uv run pytest tests/test_smoke.py::test_package_is_importable
"""Audyt kontraktu dataLayer na pmdata.pl: przechwycenie pushy i walidacja pydantic."""

from importlib.metadata import version

__version__ = version("datalayer-audit")
