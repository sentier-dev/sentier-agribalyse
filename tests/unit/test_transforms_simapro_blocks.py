"""``SimaproBlockReader`` — process blocks as text sections."""

from __future__ import annotations

from transforms import SimaproBlockReader

RAW = (
    "{SimaPro 9.6.0.1}\r\n\r\n"
    "Process\r\n\r\n"
    "Category type\r\nmaterial\r\n\r\n"
    "Process identifier\r\nAGB0001\r\n\r\n"
    "Type\r\nUnit process\r\n\r\n"
    "Comment\r\nFirst paragraph.\r\n\r\nSecond paragraph\r\nstill the comment\r\n\r\n"
    "Products\r\nBread {FR}| baking | Cut-off, U;kg;1;100;not defined;Cat;\r\n\r\n"
    "Materials/fuels\r\nFlour {FR}| milling | Cut-off, U;kg;0,7;Undefined;0;0;0;\r\n\r\n"
    "Emissions to air\r\n\r\n"
    "End\r\n\r\n"
    "Process\r\n\r\n"
    "Type\r\nSystem\r\n\r\n"
    "Waste treatment\r\nWaste {CH}| treatment | Cut-off, S;kg;1;All waste types;Cat;\r\n\r\n"
    "End\r\n\r\n"
    "Units\r\nkg;Mass;1;kg\r\n\r\nEnd\r\n"
).encode("latin-1")


class TestBlocks:
    def test_reads_every_process_block_and_nothing_else(self):
        blocks = list(SimaproBlockReader().blocks(RAW))

        assert [b.process_type for b in blocks] == ["Unit process", "System"]

    def test_sections_and_header_fields(self):
        bread = next(SimaproBlockReader().blocks(RAW))

        assert bread.identifier == "AGB0001"
        assert bread.category_type == "material"
        assert bread.product_section == "Products"
        assert bread.product_name == "Bread {FR}| baking | Cut-off, U"
        assert bread.lines("Materials/fuels") == (
            "Flour {FR}| milling | Cut-off, U;kg;0,7;Undefined;0;0;0;",
        )
        assert bread.lines("Emissions to air") == ()

    def test_a_paragraph_break_in_free_text_does_not_open_a_section(self):
        bread = next(SimaproBlockReader().blocks(RAW))

        assert "Second paragraph" not in bread.sections
        assert bread.comment == "First paragraph."

    def test_waste_treatment_is_the_product_of_a_treatment_block(self):
        treatment = list(SimaproBlockReader().blocks(RAW))[1]

        assert treatment.product_section == "Waste treatment"
        assert treatment.product_name == "Waste {CH}| treatment | Cut-off, S"

    def test_end_of_last_block_is_before_the_trailing_sections(self):
        end = SimaproBlockReader().end_of_last_block(RAW)

        assert RAW[end:].startswith(b"Units")

    def test_no_block_at_all(self):
        assert SimaproBlockReader().end_of_last_block(b"{SimaPro}\r\n") == 0
