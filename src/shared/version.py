"""pgschemadiff version, read from the installed distribution metadata."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("pgschemadiff")
except PackageNotFoundError:
    __version__ = "0+unknown"
