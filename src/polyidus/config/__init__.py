"""Reads and checks the configuration files. Everything else uses the result."""

from .loader import Config, LoadResult, load

__all__ = ["Config", "LoadResult", "load"]
