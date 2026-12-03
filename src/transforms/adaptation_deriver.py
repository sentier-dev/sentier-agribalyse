"""``AdaptationDeriver`` — find what ADEME changed in each adapted dataset.

Maintainer-side: needs ADEME's full export and an ecoinvent snapshot. For
every block named ``… - Adapted from Ecoinvent U`` it finds the ecoinvent
activity the block starts from and compares the two, line by line:

* a line whose amount equals an exchange of the source is ecoinvent's and
  is **not written** (same provider), or written as a ``repoint`` without
  its amount (another provider);
* a line with no such exchange is ADEME's and is written with its amount;
* a source exchange no line accounts for is written as a removal.

Amounts are compared, not flow names: a line is ecoinvent's when the
source has that amount in the same compartment (elementary flows) or
drawn from the same activity (inputs). When most of a block would have
to be written with its amounts, no recipe is produced for it: either the
dataset is ADEME's own in all but name, or the source is the wrong one,
and in both cases publishing it line by line is not this tool's call.

Aggregated inventories (``Type: System``) are never derived: there is
nothing to compare an inventory of some 3,000 elementary flows with.
"""

from __future__ import annotations

import ast
import re
from collections import Counter
from dataclasses import dataclass, field, replace
from functools import cached_property
from typing import Any, ClassVar

import pandas as pd

from core.logging import Logging
from matching.ecoinvent_catalog import EcoinventActivityRef, EcoinventCatalog
from matching.simapro_form_resolver import SimaproFormResolver
from registry.indexes import UnitConverter
from transforms.adapted_recipes import (
    ActivityIdentity,
    AdaptedRecipe,
    AdaptedRecipes,
    NotRebuilt,
    Repoint,
    SourceRow,
    Substitute,
)
from transforms.simapro_blocks import SimaproBlock, SimaproBlockReader


@dataclass
class _Line:
    section: str
    fields: tuple[str, ...]
    amount: float
    name: str
    unit: str
    compartment: str = ""
    ref: EcoinventActivityRef | None = None
    done: bool = False


@dataclass
class _Row:
    code: str
    amount: float
    unit: str
    compartment: str = ""
    occurrence: int = 0
    used: bool = False
    """A line accounts for this exchange."""
    kept: bool = False
    """The rebuilt dataset takes this exchange from the snapshot as it is."""
    repointed: bool = False
    """Kept at its amount, drawn from another provider."""


@dataclass(frozen=True)
class DerivedBlock:
    recipe: AdaptedRecipe | None
    not_rebuilt: NotRebuilt | None
    stats: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class AdaptationDeriver:
    catalog: EcoinventCatalog
    ei_db: str
    exchanges: pd.DataFrame
    """ecoinvent snapshot rows (waste signs already normalised)."""
    flows: dict[str, tuple[str, str]]
    """Elementary flow code → ``(top compartment, unit)``."""
    unit_converter: UnitConverter
    marker: str = "Adapted from Ecoinvent"
    agribalyse_version: str = "4.0"
    max_explicit_share: float = 0.25
    aggregated: dict[str, dict[str, Any]] = field(default_factory=dict)
    """Process identifier → curated description of the adaptation of an
    aggregated dataset (``AggregatedSpec`` keys), written by a maintainer
    from ADEME's own statement and expanded here against the snapshot."""
    flow_names: dict[str, str] = field(default_factory=dict)
    """Elementary flow code → name, for the ``remove_flows`` of a spec."""
    deleted: frozenset[str] = frozenset()
    """Identifiers on the registry's deletion list: shells the export
    emptied. The pipeline deletes them and links their consumers to the
    ecoinvent original; their recipe is the shell itself, so that the
    pipeline finds a block to delete."""
    mixes: dict[str, dict[str, Any]] = field(default_factory=dict)
    """Process identifier → curated restatement of a dataset that is ADEME's
    mix of other adapted datasets (``lines`` by section)."""
    own_values: frozenset[str] = frozenset()
    """Identifiers of blocks exempt from max_explicit_share: their
    values are documented as ADEME's own (curated source artifact)."""
    tolerance: float = 1e-2
    """Two amounts within 1% are the same amount. Wide on purpose: an
    ecoinvent amount rounded to three digits must not pass for a change."""
    exact_tolerance: float = 1e-4
    """Across compartments and kinds (ADEME moved an emission from water
    to air) only an exact repeat counts; 1% there would catch coincidences."""
    encoding: str = "latin-1"

    SYSTEM: ClassVar[str] = "System"
    COPIED: ClassVar[str] = "Copied from Ecoinvent"
    SHELL_NOTE: ClassVar[str] = (
        "Shell: the export holds no data for this dataset. The pipeline deletes it "
        "and links its consumers to the ecoinvent original."
    )
    TECHNOSPHERE: ClassVar[tuple[str, ...]] = (
        "Avoided products",
        "Materials/fuels",
        "Electricity/heat",
        "Waste to treatment",
    )
    COMPARTMENT: ClassVar[dict[str, str]] = {
        "Resources": "natural resource",
        "Emissions to air": "air",
        "Emissions to water": "water",
        "Emissions to soil": "soil",
    }
    # Sections SimaPro fills from its own implementation of ecoinvent; they
    # have no counterpart in the snapshot and no characterisation factor.
    IGNORED: ClassVar[tuple[str, ...]] = (
        "Final waste flows",
        "Non material emissions",
        "Social issues",
        "Economic issues",
    )
    PARAMETERS: ClassVar[tuple[str, ...]] = ("Input parameters", "Calculated parameters")
    PRODUCT_FIELDS: ClassVar[dict[str, int]] = {"Products": 6, "Waste treatment": 5}
    _ORIGINAL: ClassVar[re.Pattern[str]] = re.compile(
        r"original ecoinvent (?:process )?name\s*:\s*(.+?\|\s*Cut-off, [SU])", re.IGNORECASE
    )
    _NAME: ClassVar[re.Pattern[str]] = re.compile(r"^(.+?)\s*\{([^}]+)\}")
    _ARITHMETIC: ClassVar[re.Pattern[str]] = re.compile(r"^[\d\s.,eE+\-*/()]+$")
    MIN_SCALE_PAIRS: ClassVar[int] = 3
    SCALE_SHARE: ClassVar[float] = 0.6

    @property
    def _log(self) -> Any:
        return Logging.get(__name__)

    # ── public API ───────────────────────────────────────────────────────

    def derive(self, raw: bytes) -> AdaptedRecipes:
        reader = SimaproBlockReader(encoding=self.encoding)
        recipes: list[AdaptedRecipe] = []
        skipped: list[NotRebuilt] = []
        totals: Counter[str] = Counter()
        for block in reader.blocks(raw):
            if not self._is_adapted(block):
                continue
            derived = self.derive_block(block)
            totals.update(derived.stats)
            if derived.recipe is not None:
                recipes.append(derived.recipe)
            if derived.not_rebuilt is not None:
                skipped.append(derived.not_rebuilt)
                totals[f"not_rebuilt:{derived.not_rebuilt.reason}"] += 1
        self._log.info(
            "adaptations.derived", recipes=len(recipes), not_rebuilt=len(skipped), **totals
        )
        return AdaptedRecipes(
            recipes=tuple(sorted(recipes, key=lambda r: r.name)),
            not_rebuilt=tuple(sorted(skipped, key=lambda r: r.name)),
            source_database=self.ei_db,
            extra={"summary": dict(sorted(totals.items()))},
            agribalyse_version=self.agribalyse_version,
        )

    def _is_adapted(self, block: SimaproBlock) -> bool:
        """The stripper's rule, minus the copies: the marker in the name or
        in the library category of the first product line. A block filed
        under ``Copied from Ecoinvent`` whose own name does not say so and
        that has lines of its own is ADEME's dataset under the wrong
        category (AGB 4.0: an organic barley mix) and is derived as well."""
        name = block.product_name.lower()
        fields = block.product_lines[0].split(";") if block.product_lines else []
        index = self.PRODUCT_FIELDS.get(block.product_section, 6) - 1
        category = fields[index].lower() if len(fields) > index else ""
        marker = self.marker.lower()
        if marker in name or marker in category:
            return True
        misfiled = self.COPIED.lower() in category and self.COPIED.lower() not in name
        return misfiled and any(
            block.lines(section) for section in (*self.TECHNOSPHERE, *self.COMPARTMENT)
        )

    def derive_block(self, block: SimaproBlock) -> DerivedBlock:
        name, identifier = block.product_name, block.identifier
        if identifier in self.deleted:
            return self._shell(block)
        if identifier in self.mixes:
            return self._curated_mix(block, self.mixes[identifier])
        if block.process_type == self.SYSTEM:
            if identifier in self.aggregated:
                return self._from_spec(block, self.aggregated[identifier])
            return self._skip(name, identifier, "aggregated inventory")
        if len(block.product_lines) != 1:
            return self._skip(name, identifier, "several products")
        product = tuple(block.product_lines[0].split(";"))[
            : self.PRODUCT_FIELDS[block.product_section]
        ]
        amount = self._number(product[AdaptedRecipe.AMOUNT_FIELD])
        lines = self._lines(block)
        if lines is None or not amount:
            # Amounts written as expressions of SimaPro parameters cannot be
            # compared with the source; parameters that no amount uses (data
            # quality indices) do not stand in the way.
            parametrised = any(block.lines(section) for section in self.PARAMETERS)
            reason = "parameters" if parametrised and amount else "amount not readable"
            return self._skip(name, identifier, reason)
        source = self._source(block)
        wrapped = self._wrapped_original(lines, source, name)
        if wrapped is not None:
            return self._from_wrapper(block, product, lines, wrapped, amount)
        if source is None:
            # Not a wrapper: a full dataset ADEME renamed or moved.
            source = self._source_by_activity(name)
        if source is None:
            if self._is_mix_of_adapted(lines):
                return self._mix(block, product, lines)
            return self._skip(name, identifier, "no ecoinvent source found")
        rows = self._rows(source.code)
        if rows is None:
            return self._skip(name, identifier, "source not in the snapshot")
        tech_rows, bio_rows, production = rows
        base = amount / production
        scale = self._scale(lines, tech_rows, base)
        stats, repoints = self._pair(lines, tech_rows, bio_rows, base * scale)
        copies = self._copies(lines, tech_rows, bio_rows, base * scale)
        repoints += copies
        stats["copies_of_a_source_amount"] = len(copies)
        explicit = [line for line in lines if not line.done]
        n_lines = len(lines)
        stats["lines"] = n_lines
        mostly_explicit = n_lines and len(explicit) / n_lines > self.max_explicit_share
        if mostly_explicit and identifier not in self.own_values:
            return DerivedBlock(
                recipe=None,
                not_rebuilt=NotRebuilt(name, identifier, "mostly ADEME values or another source"),
                stats={},
            )
        recipe = AdaptedRecipe(
            name=name,
            identifier=identifier,
            category_type=block.category_type,
            section=block.product_section,
            product=product,
            source=self._identity(source),
            scale=scale,
            remove=tuple(
                self._source_row(row)
                for row in (*tech_rows, *bio_rows)
                if not row.kept and not row.repointed
            ),
            repoint=tuple(repoints),
            lines=self._by_section(explicit),
        )
        stats["explicit_amounts"] = len(explicit)
        stats["removed"] = len(recipe.remove)
        return DerivedBlock(recipe=recipe, not_rebuilt=None, stats=stats)

    # ── wrapper form (AGB 4.0) ───────────────────────────────────────────

    def _wrapped_original(
        self, lines: list[_Line], source: EcoinventActivityRef | None, name: str
    ) -> _Line | None:
        """The input line that brings in the ecoinvent original, when the
        block is a wrapper: some amount of the original plus override rows.

        With a source read from the block's own name, it is the input drawing
        from that activity. Without one (ADEME moved the dataset to a location
        ecoinvent does not have), it is the one input of the block's own
        product, or the block's only input.
        """
        inputs = [line for line in lines if not line.compartment]
        originals = [
            line
            for line in inputs
            if line.ref is not None
            and line.amount > 0
            and self.marker.lower() not in line.name.lower()
        ]
        if source is not None:
            return next((line for line in originals if line.ref.code == source.code), None)
        parsed = self._NAME.match(name)
        product = parsed.group(1).strip().lower() if parsed else ""
        same_product = [o for o in originals if o.ref.reference_product.lower() == product]
        if len(same_product) == 1:
            return same_product[0]
        if len(inputs) == 1 and len(originals) == 1:
            return originals[0]
        return None

    def _from_wrapper(
        self,
        block: SimaproBlock,
        product: tuple[str, ...],
        lines: list[_Line],
        wrapped: _Line,
        amount: float,
    ) -> DerivedBlock:
        """Recipe of a wrapper block. An override row that cancels an exchange
        of the original is a removal, named by its flow or provider and never
        by its amount; every other row is ADEME's own line."""
        name, identifier = block.product_name, block.identifier
        source = wrapped.ref
        rows = self._rows(source.code)
        if rows is None:
            return self._skip(name, identifier, "source not in the snapshot")
        tech_rows, bio_rows, production = rows
        share = self._in_unit(wrapped.amount, wrapped.unit, source.unit)
        if share <= 0:
            return self._skip(name, identifier, "amount not readable")
        factor = share / production
        wrapped.done = True
        stats: dict[str, int] = Counter()
        for line in lines:
            if line.done:
                continue
            row = self._cancelled(line, tech_rows, bio_rows, factor)
            if row is None:
                continue
            row.used = line.done = True
            stats["cancelled"] += 1
        repoints = self._moved(lines, tech_rows, bio_rows, factor)
        stats["repointed"] = len(repoints)
        for row in (*tech_rows, *bio_rows):
            row.kept = not row.used
        copies = self._copies(lines, tech_rows, bio_rows, factor)
        stats["copies_of_a_source_amount"] = len(copies)
        repoints += copies
        explicit = [line for line in lines if not line.done]
        recipe = AdaptedRecipe(
            name=name,
            identifier=identifier,
            category_type=block.category_type,
            section=block.product_section,
            product=product,
            source=self._identity(source),
            scale=share / amount,
            remove=tuple(
                self._source_row(row)
                for row in (*tech_rows, *bio_rows)
                if row.used and not row.repointed
            ),
            repoint=tuple(repoints),
            lines=self._by_section(explicit),
        )
        stats["wrappers"] = 1
        stats["lines"] = len(lines)
        stats["explicit_amounts"] = len(explicit)
        stats["removed"] = len(recipe.remove)
        return DerivedBlock(recipe=recipe, not_rebuilt=None, stats=stats)

    def _moved(
        self, lines: list[_Line], tech_rows: list[_Row], bio_rows: list[_Row], factor: float
    ) -> list[Repoint]:
        """Cancelled exchanges that come back at the same amount from another
        provider or as another flow (ADEME changed the location): written as
        a repoint, without the amount."""
        repoints: list[Repoint] = []
        for row in (*tech_rows, *bio_rows):
            if not row.used:
                continue
            for line in lines:
                if line.done or line.compartment != row.compartment:
                    continue
                if bool(line.compartment) != (row in bio_rows):
                    continue
                amount = self._in_unit(line.amount, line.unit, row.unit)
                if not self._close(amount, row.amount * factor):
                    continue
                line.done = row.repointed = True
                repoint = self._repoint(line, row)
                if line.compartment:
                    repoint = replace(repoint, subcompartment=line.fields[1])
                repoints.append(repoint)
                break
        return repoints

    def _cancelled(
        self, line: _Line, tech_rows: list[_Row], bio_rows: list[_Row], factor: float
    ) -> _Row | None:
        """The exchange of the original that ``line`` brings to zero."""
        if line.compartment:
            for row in bio_rows:
                if row.used or row.compartment != line.compartment:
                    continue
                amount = self._in_unit(line.amount, line.unit, row.unit)
                if self._close(amount, -row.amount * factor):
                    return row
            return None
        if line.ref is not None:
            amount = self._in_unit(line.amount, line.unit, line.ref.unit)
            row = self._find(tech_rows, lambda r, c=line.ref.code: r.code == c, amount, -factor)
            if row is not None:
                return row
        # The provider is not recognised (a name ecoinvent 3.11 no longer has):
        # an exact opposite of an input of the original is still that input.
        for row in tech_rows:
            if row.used or not row.amount:
                continue
            amount = self._in_unit(line.amount, line.unit, row.unit)
            target = -row.amount * factor
            if abs(amount - target) <= self.exact_tolerance * max(abs(amount), abs(target)):
                return row
        return None

    # ── aggregated datasets ──────────────────────────────────────────────

    def _from_spec(self, block: SimaproBlock, spec: dict[str, Any]) -> DerivedBlock:
        """A recipe for an aggregated dataset, from its curated description.

        An aggregated block is an inventory of some 3,000 elementary flows:
        there are no lines to compare. ADEME states what it changed
        ("electricity, medium voltage {FR}", "inputs relative to printing
        have been removed"); the spec says the same thing in terms of the
        source activity's inputs, and this method turns each statement into
        the exchanges it concerns. A statement that matches no exchange of
        the source is an error: the spec is wrong or the snapshot is not
        the one it was written for.
        """
        name = block.product_name
        source = self._activity(spec["source"], name)
        rows = self._rows(source.code)
        if rows is None:
            raise ValueError(f"{name}: source activity has no exchange in the snapshot")
        tech_rows, bio_rows, _ = rows
        remove: list[SourceRow] = []
        substitute: list[Substitute] = []
        taken: set[int] = set()

        def inputs(selector: dict[str, Any], what: str) -> list[_Row]:
            product = selector["reference_product"]
            hits = [
                row
                for row in tech_rows
                if id(row) not in taken
                and self._activities[row.code].reference_product == product
                and (
                    not selector.get("markets_only")
                    or self._activities[row.code].name.startswith("market")
                )
            ]
            if not hits:
                raise ValueError(f"{name}: no input {product!r} to {what} in {source.name!r}")
            taken.update(id(row) for row in hits)
            return hits

        for selector in spec.get("remove", ()):
            remove += [self._source_row(row) for row in inputs(selector, "remove")]
        for selector in spec.get("repoint", ()):
            target = self._identity(self._activity(selector["to"], name))
            substitute += [
                Substitute(row=self._source_row(row), activity=target)
                for row in inputs(selector, "repoint")
            ]
        for selector in spec.get("set", ()):
            substitute += [
                Substitute(row=self._source_row(row), amount=float(selector["amount"]))
                for row in inputs(selector, "set")
            ]
        for selector in spec.get("remove_flows", ()):
            hits = [row for row in bio_rows if self.flow_names.get(row.code) == selector["name"]]
            if not hits:
                raise ValueError(f"{name}: no flow {selector['name']!r} in {source.name!r}")
            remove += [self._source_row(row) for row in hits]
        product = tuple(block.product_lines[0].split(";"))[
            : self.PRODUCT_FIELDS[block.product_section]
        ]
        recipe = AdaptedRecipe(
            name=name,
            identifier=block.identifier,
            category_type=block.category_type,
            section=block.product_section,
            product=product,
            source=self._identity(source),
            remove=tuple(remove),
            substitute=tuple(substitute),
            note=str(spec.get("note", "")),
        )
        return DerivedBlock(
            recipe=recipe,
            not_rebuilt=None,
            stats={
                "aggregated_from_description": 1,
                "removed": len(remove),
                "substituted": len(substitute),
            },
        )

    def _activity(self, selector: dict[str, str], context: str) -> EcoinventActivityRef:
        """The one ecoinvent activity a ``{name, location[, reference_product]}`` names."""
        hits = [
            ref
            for ref in self._activities.values()
            if ref.name == selector["name"]
            and ref.location == selector["location"]
            and selector.get("reference_product", ref.reference_product) == ref.reference_product
        ]
        if len(hits) != 1:
            raise ValueError(
                f"{context}: {len(hits)} ecoinvent activities match {selector!r}; one is needed"
            )
        return hits[0]

    # ── source ───────────────────────────────────────────────────────────

    @cached_property
    def _resolver(self) -> SimaproFormResolver:
        return SimaproFormResolver(catalog=self.catalog, ei_db=self.ei_db)

    @cached_property
    def _activities(self) -> dict[str, EcoinventActivityRef]:
        return {a.code: a for a in self.catalog.activities if a.db == self.ei_db}

    @cached_property
    def _by_output(self) -> dict[str, pd.DataFrame]:
        frame = self.exchanges[self.exchanges["output_database"] == self.ei_db]
        return {str(code): rows for code, rows in frame.groupby("output_code", sort=False)}

    def _source(self, block: SimaproBlock) -> EcoinventActivityRef | None:
        resolver = self._resolver
        name = block.product_name
        hit = resolver.resolve(name)
        parsed = self._NAME.match(name)
        if hit is not None and parsed is not None:
            same_product = hit.reference_product.lower() == parsed.group(1).strip().lower()
            if hit.location == parsed.group(2).strip() and same_product:
                return hit
        original = self._ORIGINAL.search(block.comment)
        return resolver.resolve(original.group(1)) if original else None

    _ACTIVITY: ClassVar[re.Pattern[str]] = re.compile(r"^(.+?)\s*\{([^}]+)\}\s*\|\s*([^|]+?)\s*\|")
    FALLBACK_LOCATIONS: ClassVar[tuple[str, ...]] = ("RoW", "GLO")

    def _source_by_activity(self, name: str) -> EcoinventActivityRef | None:
        """The source of a dataset ADEME renamed or moved: same activity name,
        the reference product the block's own product name starts with
        (``Soybean oil, crude, cut-off date 2008, conventional`` is ecoinvent's
        ``soybean oil, crude``), at the block's location or, when ecoinvent
        does not have it there, at the rest-of-world one."""
        parsed = self._ACTIVITY.match(name)
        if parsed is None:
            return None
        display, location, activity = (g.strip() for g in parsed.groups())
        same_activity = [
            a
            for a in self._activities.values()
            if a.name.lower() == activity.lower()
            and display.lower().startswith(a.reference_product.lower())
        ]
        if not same_activity:
            return None
        longest = max(len(a.reference_product) for a in same_activity)
        candidates = [a for a in same_activity if len(a.reference_product) == longest]
        for wanted in (location, *self.FALLBACK_LOCATIONS):
            hits = [a for a in candidates if a.location == wanted]
            if len(hits) == 1:
                return hits[0]
        return None

    def _rows(self, code: str) -> tuple[list[_Row], list[_Row], float] | None:
        frame = self._by_output.get(code)
        if frame is None:
            return None
        units = {ref_code: ref.unit for ref_code, ref in self._activities.items()}
        production = 1.0
        tech: list[_Row] = []
        bio: list[_Row] = []
        for row in frame.itertuples(index=False):
            input_code, amount = str(row.input_code), float(row.amount)
            if row.type == "production":
                production = amount
            elif row.type == "biosphere":
                compartment, unit = self.flows.get(input_code, ("", ""))
                bio.append(_Row(input_code, amount, unit, compartment))
            else:
                tech.append(_Row(input_code, amount, units.get(input_code, "")))
        for group in (tech, bio):
            self._number_occurrences(group)
        return tech, bio, production or 1.0

    @staticmethod
    def _number_occurrences(rows: list[_Row]) -> None:
        by_code: dict[str, list[_Row]] = {}
        for row in rows:
            by_code.setdefault(row.code, []).append(row)
        for same in by_code.values():
            for rank, row in enumerate(sorted(same, key=lambda r: r.amount)):
                row.occurrence = rank

    # ── lines ────────────────────────────────────────────────────────────

    def _lines(self, block: SimaproBlock) -> list[_Line] | None:
        resolver = self._resolver
        lines: list[_Line] = []
        for section in self.TECHNOSPHERE:
            for text in block.lines(section):
                parts = text.split(";")
                amount = self._number(parts[2])
                if amount is None:
                    return None
                lines.append(
                    _Line(
                        section=section,
                        fields=(parts[0], parts[1], self._amount_text(parts[2], amount)),
                        amount=amount,
                        name=parts[0],
                        unit=parts[1],
                        ref=resolver.resolve(parts[0]),
                    )
                )
        for section, compartment in self.COMPARTMENT.items():
            for text in block.lines(section):
                parts = text.split(";")
                amount = self._number(parts[3])
                if amount is None:
                    return None
                lines.append(
                    _Line(
                        section=section,
                        fields=(*parts[:3], self._amount_text(parts[3], amount)),
                        amount=amount,
                        name=parts[0],
                        unit=parts[2],
                        compartment=compartment,
                    )
                )
        return lines

    @classmethod
    def _number(cls, text: str) -> float | None:
        """A SimaPro amount: a decimal-comma number or plain arithmetic (``3/20``)."""
        cleaned = text.strip().replace(",", ".")
        if not cleaned:
            return None
        try:
            return float(cleaned)
        except ValueError:
            pass
        if not cls._ARITHMETIC.match(cleaned):
            return None
        try:
            tree = ast.parse(cleaned, mode="eval")
        except SyntaxError:
            return None
        return cls._evaluate(tree.body)

    @staticmethod
    def _amount_text(text: str, amount: float) -> str:
        """The amount as it is written out. A plain number keeps ADEME's
        spelling; an expression is replaced by its value, because its terms
        can be ecoinvent amounts (``0,44*0``)."""
        try:
            float(text.strip().replace(",", "."))
        except ValueError:
            return repr(amount).replace(".", ",")
        return text.strip()

    @classmethod
    def _evaluate(cls, node: ast.AST) -> float | None:
        if isinstance(node, ast.Constant) and isinstance(node.value, int | float):
            return float(node.value)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
            value = cls._evaluate(node.operand)
            if value is None:
                return None
            return -value if isinstance(node.op, ast.USub) else value
        if isinstance(node, ast.BinOp):
            left, right = cls._evaluate(node.left), cls._evaluate(node.right)
            if left is None or right is None:
                return None
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div) and right:
                return left / right
        return None

    # ── comparison ───────────────────────────────────────────────────────

    def _close(self, a: float, b: float) -> bool:
        return abs(a - b) <= self.tolerance * max(abs(a), abs(b))

    def _multiplier(self, unit: str, target_unit: str) -> float:
        """``unit`` → ``target_unit``. Units the registry cannot relate are
        taken as the same unit: an amount that then equals ecoinvent's is
        treated as ecoinvent's, which is the safe side."""
        multiplier = self.unit_converter.multiplier(unit, target_unit)
        return 1.0 if multiplier is None else multiplier

    def _in_unit(self, amount: float, unit: str, target_unit: str) -> float:
        return amount * self._multiplier(unit, target_unit)

    def _scale(self, lines: list[_Line], tech_rows: list[_Row], base: float) -> float:
        """One factor on every source amount, when the inputs agree on it."""
        ratios: list[float] = []
        taken: set[int] = set()
        for line in lines:
            if line.ref is None:
                continue
            amount = self._in_unit(line.amount, line.unit, line.ref.unit)
            for index, row in enumerate(tech_rows):
                if index in taken or row.code != line.ref.code or not row.amount or not amount:
                    continue
                taken.add(index)
                ratios.append(amount / (row.amount * base))
                break
        if len(ratios) < self.MIN_SCALE_PAIRS:
            return 1.0
        keyed = Counter(float(f"{ratio:.4g}") for ratio in ratios)
        ratio, count = keyed.most_common(1)[0]
        if count / len(ratios) < self.SCALE_SHARE or self._close(ratio, 1.0) or ratio <= 0:
            return 1.0
        exact = [r for r in ratios if float(f"{r:.4g}") == ratio]
        return sum(exact) / len(exact)

    def _pair(
        self, lines: list[_Line], tech_rows: list[_Row], bio_rows: list[_Row], factor: float
    ) -> tuple[dict[str, int], list[Repoint]]:
        stats: dict[str, int] = Counter()
        repoints: list[Repoint] = []
        tech = [line for line in lines if not line.compartment]
        # 1. Same provider, same amount: ecoinvent's exchange, nothing to write.
        #    When the line names another adapted dataset, it must keep that name.
        for line in tech:
            if line.ref is None:
                continue
            amount = self._in_unit(line.amount, line.unit, line.ref.unit)
            row = self._find(
                tech_rows, lambda r, c=line.ref.code, a=amount: r.code == c, amount, factor
            )
            if row is None:
                continue
            row.used = line.done = True
            if self.marker.lower() in line.name.lower():
                row.repointed = True
                repoints.append(self._repoint(line, row))
                stats["repointed_to_adapted"] += 1
            else:
                row.kept = True
                stats["unchanged_inputs"] += 1
        # 2. Same provider, another amount: ADEME's value replaces ecoinvent's.
        for line in tech:
            if line.done or line.ref is None:
                continue
            row = next((r for r in tech_rows if not r.used and r.code == line.ref.code), None)
            if row is not None:
                row.used = True
                stats["changed_inputs"] += 1
        # 3. Another provider, ecoinvent's amount: a repoint, written without amount.
        for line in tech:
            if line.done:
                continue
            row = self._find_same_amount(line, tech_rows, factor)
            if row is None:
                continue
            row.used = row.repointed = line.done = True
            repoints.append(self._repoint(line, row))
            stats["repointed"] += 1
        stats["added_inputs"] = sum(1 for line in tech if not line.done)
        # Elementary flows: the same amount in the same compartment.
        for line in lines:
            if not line.compartment:
                continue
            row = None
            for candidate in bio_rows:
                if candidate.used or candidate.compartment != line.compartment:
                    continue
                amount = self._in_unit(line.amount, line.unit, candidate.unit)
                if self._close(amount, candidate.amount * factor):
                    row = candidate
                    break
            if row is not None:
                row.used = row.kept = line.done = True
                stats["unchanged_flows"] += 1
            else:
                stats["explicit_flows"] += 1
        return stats, repoints

    def _find(self, rows: list[_Row], accept: Any, amount: float, factor: float) -> Any:
        for row in rows:
            if not row.used and accept(row) and self._close(amount, row.amount * factor):
                return row
        return None

    def _find_same_amount(self, line: _Line, rows: list[_Row], factor: float) -> _Row | None:
        for row in rows:
            if row.used:
                continue
            if self._close(self._in_unit(line.amount, line.unit, row.unit), row.amount * factor):
                return row
        return None

    # ── output ───────────────────────────────────────────────────────────

    def _repoint(self, line: _Line, row: _Row) -> Repoint:
        return Repoint(
            row=self._source_row(row),
            section=line.section,
            to=line.name,
            unit=line.unit,
            multiplier=self._multiplier(row.unit, line.unit),
        )

    def _copies(
        self, lines: list[_Line], tech: list[_Row], bio: list[_Row], factor: float
    ) -> list[Repoint]:
        """Lines still to be written whose amount is an amount of the source.

        Pairing leaves such a line unpaired when the exchange it equals is
        already accounted for: ADEME entered the value a second time (each
        material of a dataset sent to its waste treatment, kilogram for
        kilogram; one emission split over two compartments, or moved to
        another one). The amount is
        still ecoinvent's, so the line is written as a reference to that
        exchange, not with its amount.
        """
        copies: list[Repoint] = []
        for line in lines:
            if line.done:
                continue
            same_kind = (
                [r for r in bio if r.compartment == line.compartment] if line.compartment else tech
            )
            row = self._equal_row(line, same_kind, factor, self.tolerance) or self._equal_row(
                line, [*tech, *bio], factor, self.exact_tolerance
            )
            if row is None:
                continue
            line.done = True
            copies.append(
                Repoint(
                    row=self._source_row(row),
                    section=line.section,
                    to=line.name,
                    unit=line.unit,
                    multiplier=self._multiplier(row.unit, line.unit),
                    subcompartment=line.fields[1] if line.compartment else None,
                    copy=True,
                )
            )
        return copies

    def _equal_row(
        self, line: _Line, rows: list[_Row], factor: float, tolerance: float
    ) -> _Row | None:
        for row in rows:
            if not row.amount:
                continue
            amount = self._in_unit(line.amount, line.unit, row.unit)
            target = row.amount * factor
            if abs(amount - target) <= tolerance * max(abs(amount), abs(target)):
                return row
        return None

    def _source_row(self, row: _Row) -> SourceRow:
        # An elementary flow missing from the catalog has no compartment here;
        # anything that is not an activity of the snapshot is a flow.
        if row.compartment or row.code in self.flows or row.code not in self._activities:
            return SourceRow(flow=row.code, occurrence=row.occurrence)
        return SourceRow(
            activity=self._identity(self._activities[row.code]), occurrence=row.occurrence
        )

    @staticmethod
    def _identity(ref: EcoinventActivityRef) -> ActivityIdentity:
        return ActivityIdentity(
            name=ref.name, reference_product=ref.reference_product, location=ref.location
        )

    @staticmethod
    def _by_section(lines: list[_Line]) -> tuple[tuple[str, tuple[tuple[str, ...], ...]], ...]:
        grouped: dict[str, list[tuple[str, ...]]] = {}
        for line in lines:
            grouped.setdefault(line.section, []).append(line.fields)
        return tuple((section, tuple(rows)) for section, rows in grouped.items())

    def _is_mix_of_adapted(self, lines: list[_Line]) -> bool:
        """Only inputs, each of them another adapted dataset, a dataset that
        is not ecoinvent's at all (ADEME's own), or set to zero."""
        return bool(lines) and all(
            not line.compartment
            and (self.marker.lower() in line.name.lower() or line.ref is None or not line.amount)
            for line in lines
        )

    def _mix(
        self, block: SimaproBlock, product: tuple[str, ...], lines: list[_Line]
    ) -> DerivedBlock:
        recipe = AdaptedRecipe(
            name=block.product_name,
            identifier=block.identifier,
            category_type=block.category_type,
            section=block.product_section,
            product=product,
            source=None,
            lines=self._by_section([line for line in lines if line.amount]),
        )
        return DerivedBlock(recipe=recipe, not_rebuilt=None, stats={"mixes_of_adapted": 1})

    def _product(self, block: SimaproBlock) -> tuple[str, ...]:
        return tuple(block.product_lines[0].split(";"))[
            : self.PRODUCT_FIELDS[block.product_section]
        ]

    def _shell(self, block: SimaproBlock) -> DerivedBlock:
        """A block on the deletion list, restated without any line."""
        recipe = AdaptedRecipe(
            name=block.product_name,
            identifier=block.identifier,
            category_type=block.category_type,
            section=block.product_section,
            product=self._product(block),
            source=None,
            note=self.SHELL_NOTE,
        )
        return DerivedBlock(recipe=recipe, not_rebuilt=None, stats={"shells": 1})

    def _curated_mix(self, block: SimaproBlock, spec: dict[str, Any]) -> DerivedBlock:
        recipe = AdaptedRecipe(
            name=block.product_name,
            identifier=block.identifier,
            category_type=block.category_type,
            section=block.product_section,
            product=self._product(block),
            source=None,
            lines=tuple(
                (section, tuple(tuple(row) for row in rows))
                for section, rows in spec["lines"].items()
            ),
            note=str(spec.get("note", "")),
        )
        return DerivedBlock(recipe=recipe, not_rebuilt=None, stats={"curated_mixes": 1})

    @staticmethod
    def _skip(name: str, identifier: str, reason: str) -> DerivedBlock:
        return DerivedBlock(recipe=None, not_rebuilt=NotRebuilt(name, identifier, reason))
