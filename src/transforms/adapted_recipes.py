"""``AdaptedRecipes`` — ADEME's changes to ecoinvent datasets, without ecoinvent data.

ADEME's export holds datasets named ``… - Adapted from Ecoinvent U``: an
ecoinvent dataset with a few values changed. They are licensed ecoinvent
data and are not published. What is published instead is one *recipe* per
dataset: which ecoinvent activity it starts from, and what ADEME changed.

* ``source`` — the ecoinvent activity, by name, reference product and
  location.
* ``scale`` — one factor on every amount taken from the source (a change
  of unit or of reference amount).
* ``remove`` — exchanges of the source that the adapted dataset does not
  have (or has with another amount: then the new amount is in ``lines``).
* ``repoint`` — exchanges kept with ecoinvent's amount but drawn from
  another provider (French electricity, another adapted dataset, an
  Agribalyse process). The amount is not written: it is read from the
  user's ecoinvent.
* ``lines`` — the lines whose amount is ADEME's own, in SimaPro form.

An exchange of the source that ADEME left alone is not mentioned at all,
so a recipe holds no ecoinvent amount. ``AdaptedRebuilder`` applies the
recipes to the user's ecoinvent snapshot.

The recipes are rendered as SimaPro process blocks (ADEME's lines plus one
placeholder line per ``repoint``) and parsed with the rest of the CSV, so
they are named, linked and scored exactly like the blocks they replace.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar


@dataclass(frozen=True)
class ActivityIdentity:
    """An ecoinvent activity, the way ecoinvent itself names it."""

    name: str
    reference_product: str
    location: str

    def to_json(self) -> dict[str, str]:
        return {
            "name": self.name,
            "reference_product": self.reference_product,
            "location": self.location,
        }

    @classmethod
    def from_json(cls, payload: dict[str, str]) -> ActivityIdentity:
        return cls(
            name=payload["name"],
            reference_product=payload["reference_product"],
            location=payload["location"],
        )


@dataclass(frozen=True)
class SourceRow:
    """One exchange of the source activity.

    A technosphere exchange is named by the activity it draws from, an
    elementary one by its flow identifier. ``occurrence`` tells apart
    several exchanges with the same input: their rank by ascending amount.
    """

    activity: ActivityIdentity | None = None
    flow: str | None = None
    occurrence: int = 0

    def to_json(self) -> dict[str, Any]:
        payload: dict[str, Any] = (
            {"input": self.activity.to_json()} if self.activity is not None else {"flow": self.flow}
        )
        if self.occurrence:
            payload["occurrence"] = self.occurrence
        return payload

    @classmethod
    def from_json(cls, payload: dict[str, Any]) -> SourceRow:
        activity = payload.get("input")
        return cls(
            activity=ActivityIdentity.from_json(activity) if activity else None,
            flow=payload.get("flow"),
            occurrence=int(payload.get("occurrence", 0)),
        )


@dataclass(frozen=True)
class Repoint:
    """A line of ADEME's whose amount is the amount of a source exchange.

    The usual case moves the exchange: same amount, drawn from ``to``
    instead (``copy`` false; the source exchange is not kept). With
    ``copy`` the source exchange stays as it is and the line is an
    additional one with the same amount (ADEME sends each material of a
    dataset to a waste treatment, kilogram for kilogram). Either way the
    amount is not written; it is read from the user's ecoinvent.
    """

    row: SourceRow
    section: str
    to: str
    unit: str
    multiplier: float = 1.0
    """Unit conversion, ecoinvent's unit of the exchange → ``unit``."""
    subcompartment: str | None = None
    """Set for an elementary flow: ``to`` is then the flow name."""
    copy: bool = False

    def to_json(self) -> dict[str, Any]:
        payload = {**self.row.to_json(), "section": self.section, "to": self.to, "unit": self.unit}
        if self.multiplier != 1.0:
            payload["multiplier"] = self.multiplier
        if self.subcompartment is not None:
            payload["subcompartment"] = self.subcompartment
        if self.copy:
            payload["copy"] = True
        return payload

    @classmethod
    def from_json(cls, payload: dict[str, Any]) -> Repoint:
        return cls(
            row=SourceRow.from_json(payload),
            section=payload["section"],
            to=payload["to"],
            unit=payload["unit"],
            multiplier=float(payload.get("multiplier", 1.0)),
            subcompartment=payload.get("subcompartment"),
            copy=bool(payload.get("copy", False)),
        )


@dataclass(frozen=True)
class Substitute:
    """A source exchange drawn from another ecoinvent activity, or given
    another amount.

    Used where ADEME's adaptation is known as a rule and not line by line
    (the aggregated datasets: "electricity, medium voltage {FR}"). The
    replacement activity is named the way ecoinvent names it, so the
    rebuilt exchange points straight at the user's ecoinvent. ``amount``
    is ADEME's own value per unit of product when ADEME changed it;
    otherwise ecoinvent's amount is kept and not written.
    """

    row: SourceRow
    activity: ActivityIdentity | None = None
    amount: float | None = None

    def to_json(self) -> dict[str, Any]:
        payload = self.row.to_json()
        if self.activity is not None:
            payload["to_activity"] = self.activity.to_json()
        if self.amount is not None:
            payload["amount"] = self.amount
        return payload

    @classmethod
    def from_json(cls, payload: dict[str, Any]) -> Substitute:
        activity = payload.get("to_activity")
        return cls(
            row=SourceRow.from_json(payload),
            activity=ActivityIdentity.from_json(activity) if activity else None,
            amount=payload.get("amount"),
        )


@dataclass(frozen=True)
class AdaptedRecipe:
    name: str
    identifier: str
    category_type: str
    section: str
    product: tuple[str, ...]
    source: ActivityIdentity | None
    """``None`` for a mix ADEME made of other adapted datasets: every line
    is ADEME's and nothing is read from ecoinvent."""
    scale: float = 1.0
    remove: tuple[SourceRow, ...] = ()
    repoint: tuple[Repoint, ...] = ()
    lines: tuple[tuple[str, tuple[tuple[str, ...], ...]], ...] = ()
    """``(section, lines)`` pairs; a line is its SimaPro fields up to the amount."""
    substitute: tuple[Substitute, ...] = ()
    note: str = ""
    """ADEME's own description of the adaptation, for a recipe written
    from that description (aggregated datasets)."""

    AMOUNT_FIELD: ClassVar[int] = 2

    @property
    def amount(self) -> float:
        """The amount of product the block is written for."""
        return float(self.product[self.AMOUNT_FIELD].replace(",", "."))

    @property
    def n_explicit_amounts(self) -> int:
        return sum(len(lines) for _, lines in self.lines)

    def to_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "identifier": self.identifier,
            "category_type": self.category_type,
            "section": self.section,
            "product": list(self.product),
            "source": self.source.to_json() if self.source is not None else None,
            "scale": self.scale,
            "remove": [row.to_json() for row in self.remove],
            "repoint": [repoint.to_json() for repoint in self.repoint],
            "lines": {section: [list(line) for line in lines] for section, lines in self.lines},
            **(
                {"substitute": [row.to_json() for row in self.substitute]}
                if self.substitute
                else {}
            ),
            **({"note": self.note} if self.note else {}),
        }

    @classmethod
    def from_json(cls, payload: dict[str, Any]) -> AdaptedRecipe:
        return cls(
            name=payload["name"],
            identifier=payload["identifier"],
            category_type=payload.get("category_type", ""),
            section=payload["section"],
            product=tuple(payload["product"]),
            source=(
                ActivityIdentity.from_json(payload["source"]) if payload.get("source") else None
            ),
            scale=float(payload.get("scale", 1.0)),
            remove=tuple(SourceRow.from_json(row) for row in payload.get("remove", ())),
            repoint=tuple(Repoint.from_json(row) for row in payload.get("repoint", ())),
            lines=tuple(
                (section, tuple(tuple(line) for line in lines))
                for section, lines in payload.get("lines", {}).items()
            ),
            substitute=tuple(Substitute.from_json(row) for row in payload.get("substitute", ())),
            note=payload.get("note", ""),
        )


@dataclass(frozen=True)
class NotRebuilt:
    """An adapted dataset for which no recipe is published, and why."""

    name: str
    identifier: str
    reason: str

    def to_json(self) -> dict[str, str]:
        return {"name": self.name, "identifier": self.identifier, "reason": self.reason}


@dataclass(frozen=True)
class AdaptedRecipes:
    recipes: tuple[AdaptedRecipe, ...] = ()
    not_rebuilt: tuple[NotRebuilt, ...] = ()
    source_database: str = ""
    extra: dict[str, Any] = field(default_factory=dict)
    agribalyse_version: str = "4.0"

    NAME: ClassVar[str] = "agribalyse-{version}-adapted-processes"
    DESCRIPTION: ClassVar[str] = (
        "What ADEME changed in the ecoinvent datasets that Agribalyse {version} holds as "
        "'Adapted from Ecoinvent'. One entry per dataset: the ecoinvent activity it starts "
        "from, the exchanges removed, the exchanges drawn from another provider, and the "
        "lines whose amount is ADEME's own. Exchanges ADEME left unchanged are not listed, "
        "so the file holds no ecoinvent amount; the pipeline reads them from the user's "
        "own ecoinvent snapshot. 'not_rebuilt' lists the adapted datasets without a recipe."
    )

    @classmethod
    def load(cls, path: Path) -> AdaptedRecipes:
        if not path.exists():
            return cls()
        payload = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            recipes=tuple(AdaptedRecipe.from_json(row) for row in payload.get("processes", ())),
            not_rebuilt=tuple(NotRebuilt(**row) for row in payload.get("not_rebuilt", ())),
            source_database=payload.get("source_database", ""),
        )

    def to_json(self) -> dict[str, Any]:
        return {
            "name": self.NAME.format(version=self.agribalyse_version),
            "description": self.DESCRIPTION.format(version=self.agribalyse_version),
            "source_database": self.source_database,
            **self.extra,
            "processes": [recipe.to_json() for recipe in self.recipes],
            "not_rebuilt": [row.to_json() for row in self.not_rebuilt],
        }

    def dump(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(self.to_json(), indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
        )


@dataclass(frozen=True)
class AdaptedBlockRenderer:
    """Recipes → SimaPro process blocks holding ADEME's lines only.

    A ``repoint`` becomes a line with a placeholder amount and a tag in its
    comment field; ``AdaptedRebuilder`` finds the parsed exchange by that
    tag and writes the amount it reads from the ecoinvent snapshot.
    """

    encoding: str = "latin-1"
    newline: str = "\r\n"

    TAG: ClassVar[str] = "adapted-recipe-repoint:"
    PLACEHOLDER: ClassVar[str] = "1"
    UNCERTAINTY: ClassVar[tuple[str, ...]] = ("Undefined", "0", "0", "0")
    # SimaPro's own section order inside a process block.
    SECTION_ORDER: ClassVar[tuple[str, ...]] = (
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
    )

    def render(self, recipes: AdaptedRecipes) -> bytes:
        nl = self.newline
        text = "".join(
            "".join(line + nl for line in self._lines(recipe)[0]) for recipe in recipes.recipes
        )
        return text.encode(self.encoding)

    def placeholder_offsets(self, recipe: AdaptedRecipe) -> dict[int, int]:
        """Repoint index → number of lines between the block's product line
        and that repoint's placeholder line.

        The importer keeps the line number of every exchange, and that is
        the one thing it keeps for inputs and elementary flows alike (an
        elementary flow loses its comment field), so a placeholder is found
        by where it stands in its block.
        """
        return self._lines(recipe)[1]

    @staticmethod
    def _comment(recipe: AdaptedRecipe) -> str:
        if recipe.source is None:
            return "ADEME's mix of adapted datasets."
        return (
            f"Rebuilt from the ecoinvent activity '{recipe.source.name}' "
            f"({recipe.source.location}) and ADEME's changes."
        )

    @classmethod
    def tag(cls, index: int) -> str:
        return f"{cls.TAG}{index}"

    def _lines(self, recipe: AdaptedRecipe) -> tuple[list[str], dict[int, int]]:
        """The block as text lines, and the placeholder offsets."""
        by_section: dict[str, list[tuple[str, int | None]]] = {
            section: [] for section in self.SECTION_ORDER
        }
        for section, lines in recipe.lines:
            by_section.setdefault(section, []).extend(
                (";".join([*line, *self.UNCERTAINTY, ""]), None) for line in lines
            )
        for index, repoint in enumerate(recipe.repoint):
            head = (
                [repoint.to, repoint.unit]
                if repoint.subcompartment is None
                else [repoint.to, repoint.subcompartment, repoint.unit]
            )
            by_section.setdefault(repoint.section, []).append(
                (";".join([*head, self.PLACEHOLDER, *self.UNCERTAINTY, self.tag(index)]), index)
            )
        header: list[tuple[str, list[str]]] = [
            ("Category type", [recipe.category_type]),
            ("Process identifier", [recipe.identifier]),
            ("Type", ["Unit process"]),
            ("Process name", [""]),
            ("Status", [""]),
            ("Infrastructure", ["No"]),
            ("Comment", [self._comment(recipe)]),
            ("System description", [""]),
        ]
        out = ["Process", ""]
        for name, values in header:
            out += [name, *values, ""]
        out += [recipe.section, ";".join([*recipe.product, ""]), ""]
        product_line = len(out) - 2
        offsets: dict[int, int] = {}
        for section in self.SECTION_ORDER:
            out.append(section)
            for text, index in by_section[section]:
                if index is not None:
                    offsets[index] = len(out) - product_line
                out.append(text)
            out.append("")
        out += ["Input parameters", "", "Calculated parameters", "", "End", ""]
        return out, offsets
