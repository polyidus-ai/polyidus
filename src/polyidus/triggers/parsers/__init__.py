"""One parser per drift tool. To add a tool: a Tool value, a parser, and a line here."""

from polyidus.core.drift import Tool

from .base import DriftParser, ParseError
from .custom import CustomParser
from .evidently import EvidentlyParser

PARSERS: dict[Tool, DriftParser] = {
    Tool.EVIDENTLY: EvidentlyParser(),
    Tool.CUSTOM: CustomParser(),
}

__all__ = ["PARSERS", "DriftParser", "ParseError"]
