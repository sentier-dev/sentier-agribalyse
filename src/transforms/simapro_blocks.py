"""``SimaproBlockReader`` — the process blocks of a SimaPro CSV, as text sections.

A light reader for maintainer-side tools that need the lines of a block
as ADEME wrote them (names, units, amounts as text). It does not replace
the importer: nothing is linked, converted or evaluated.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import ClassVar


@dataclass(frozen=True)
class SimaproBlock:
    """One ``Process`` … ``End`` block: section name → its lines."""

    sections: dict[str, tuple[str, ...]]

    PRODUCT_SECTIONS: ClassVar[tuple[str, ...]] = ("Products", "Waste treatment")

    def lines(self, section: str) -> tuple[str, ...]:
        return self.sections.get(section, ())

    def first(self, section: str) -> str:
        lines = self.lines(section)
        return lines[0].strip() if lines else ""

    @property
    def product_section(self) -> str:
        for section in self.PRODUCT_SECTIONS:
            if self.lines(section):
                return section
        return ""

    @property
    def product_lines(self) -> tuple[str, ...]:
        return self.lines(self.product_section)

    @property
    def product_name(self) -> str:
        lines = self.product_lines
        return lines[0].split(";", 1)[0] if lines else ""

    @property
    def identifier(self) -> str:
        return self.first("Process identifier")

    @property
    def process_type(self) -> str:
        return self.first("Type")

    @property
    def category_type(self) -> str:
        return self.first("Category type")

    @property
    def comment(self) -> str:
        return " ".join(self.lines("Comment"))


@dataclass(frozen=True)
class SimaproBlockReader:
    encoding: str = "latin-1"

    # Every section header a process block can hold. A line that follows a
    # blank line and is not one of these belongs to a multi-line free-text
    # field (comments keep their paragraph breaks) and is ignored.
    SECTIONS: ClassVar[frozenset[str]] = frozenset(
        {
            "Category type",
            "Process identifier",
            "Type",
            "Process name",
            "Status",
            "Time period",
            "Geography",
            "Technology",
            "Representativeness",
            "Multiple output allocation",
            "Substitution allocation",
            "Waste treatment allocation",
            "Cut off rules",
            "Capital goods",
            "Boundary with nature",
            "Infrastructure",
            "Date",
            "Record",
            "Generator",
            "External documents",
            "Literature references",
            "Collection method",
            "Data treatment",
            "Verification",
            "Comment",
            "Allocation rules",
            "System description",
            "Products",
            "Waste treatment",
            "Avoided products",
            "Resources",
            "Materials/fuels",
            "Electricity/heat",
            "Emissions to air",
            "Emissions to water",
            "Emissions to soil",
            "Final waste flows",
            "Non material emissions",
            "Social issues",
            "Economic issues",
            "Waste to treatment",
            "Input parameters",
            "Calculated parameters",
        }
    )
    BLOCK: ClassVar[re.Pattern[bytes]] = re.compile(
        rb"^Process\r?\n.*?^End\r?\n(?:\r?\n)*", re.MULTILINE | re.DOTALL
    )

    def blocks(self, raw: bytes) -> Iterator[SimaproBlock]:
        for match in self.BLOCK.finditer(raw):
            yield self.parse(match.group(0))

    def parse(self, block: bytes) -> SimaproBlock:
        sections: dict[str, list[str]] = {}
        current: str | None = None
        for line in block.decode(self.encoding).splitlines()[1:]:
            if not line.strip():
                current = None
                continue
            if current is None:
                header = line.strip()
                if header in self.SECTIONS:
                    current = header
                    sections.setdefault(current, [])
                continue
            sections[current].append(line)
        return SimaproBlock(sections={name: tuple(lines) for name, lines in sections.items()})

    def end_of_last_block(self, raw: bytes) -> int:
        """Offset just after the last process block (0 when there is none)."""
        end = 0
        for match in self.BLOCK.finditer(raw):
            end = match.end()
        return end
