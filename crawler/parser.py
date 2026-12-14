"""Parser contract for a manufacturer page or an indexed text extract."""
from typing import Protocol

Raw = dict[str, tuple[str | None, str | None]]


class Parser(Protocol):
    def __call__(self, content: bytes | dict, url: str) -> tuple[dict, Raw]: ...


def parse_page(content: bytes | dict, url: str, parser: Parser | None = None):
    if parser is None:
        from .sources.toshiba import parse as parser
    return parser(content, url)

