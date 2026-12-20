"""Shopstack: declarative, reproducible infrastructure and application deployment."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("shopstack")
except PackageNotFoundError:  # pragma: no cover - uninstalled source checkout only
    __version__ = "0.0.0+unknown"

__all__ = ["__version__"]
