"""The ODM 2.0 stylesheet renders items at every group level, in OrderNumber order.

The Phase 1 POC stylesheet rendered ItemRefs only under a Concept, so a CRF with items directly
on a Form or Section rendered headings with no fields under them. These tests run the bundled
stylesheet through ``render.render_html``, as ``--html`` does. saxonche is an optional
dependency, so the module is skipped without it.
"""
from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path

import pytest

pytest.importorskip("saxonche")

from generators.crf.render import render_html  # noqa: E402

ODM = "{http://www.cdisc.org/ns/odm/v2.0}"


class _Page(HTMLParser):
    """The text of each item row's question cell and of each group heading, in document order."""

    def __init__(self) -> None:
        super().__init__()
        self.questions: list[str] = []
        self.headings: list[str] = []
        self._into: list[str] | None = None
        self._end = ""
        self._text: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "td" and dict(attrs).get("class") == "field-label":
            self._into, self._end, self._text = self.questions, "td", []
        elif tag in ("h2", "h3", "h4"):
            self._into, self._end, self._text = self.headings, tag, []

    def handle_endtag(self, tag):
        if self._into is not None and tag == self._end:
            text = " ".join("".join(self._text).split())
            self._into.append(text.removeprefix("* "))  # the mandatory marker
            self._into = None

    def handle_data(self, data):
        if self._into is not None:
            self._text.append(data)


def _render(odm_file: Path, out_dir: Path) -> dict[str, _Page]:
    """Render the blank CRF and the aCRF; returns the parsed pages keyed ``crf`` and ``acrf``."""
    pages = {}
    for path in render_html(str(odm_file), str(out_dir), "2.0"):
        page = _Page()
        page.feed(path.read_text(encoding="utf-8"))
        pages[path.stem.rsplit("_", 1)[-1]] = page
    return pages


def _expected_questions(odm_file: Path) -> list[str]:
    """Each Form's items, walked through its ItemGroupRefs in OrderNumber order (none first, stable)."""
    mdv = ET.parse(odm_file).getroot().find(f"{ODM}Study/{ODM}MetaDataVersion")
    groups = {g.get("OID"): g for g in mdv.iter(f"{ODM}ItemGroupDef")}
    items = {i.get("OID"): i for i in mdv.iter(f"{ODM}ItemDef")}

    def label(item: ET.Element) -> str:
        for tag in ("Prompt", "Question"):
            text = item.find(f"{ODM}{tag}/{ODM}TranslatedText")
            if text is not None:
                return " ".join((text.text or "").split())
        return item.get("Name")

    def order(ref: ET.Element) -> float:
        value = ref.get("OrderNumber")
        return float(value) if value is not None else -math.inf

    def walk(group: ET.Element) -> list[str]:
        out: list[str] = []
        refs = [c for c in group if c.tag in (f"{ODM}ItemRef", f"{ODM}ItemGroupRef")]
        for ref in sorted(refs, key=order):
            if ref.tag == f"{ODM}ItemRef":
                out.append(label(items[ref.get("ItemOID")]))
            else:
                out.extend(walk(groups[ref.get("ItemGroupOID")]))
        return out

    return [q for g in groups.values() if g.get("Type") == "Form" for q in walk(g)]


class TestItemsOutsideConcepts:
    """A CRF not built from Biomedical Concepts: items on the Form, a Section and a Dataset group."""

    @pytest.fixture(scope="class")
    def pages(self, tmp_path_factory) -> dict[str, _Page]:
        odm_file = Path(__file__).parent / "fixtures" / "odm20-items-on-sections.xml"
        return _render(odm_file, tmp_path_factory.mktemp("html"))

    @pytest.mark.parametrize("rendering", ["crf", "acrf"])
    def test_every_item_renders_in_order_number_order(self, pages, rendering):
        numbers = [q.split(":")[0] for q in pages[rendering].questions]
        assert numbers == ["Q1", "Q2", "Q3", "Q4", "Q5", "Q6", "Q7"]

    def test_groups_render_in_order_number_order(self, pages):
        assert pages["acrf"].headings == ["Plain Form", "Plain Section", "Nested Concept", "Dataset Group"]


class TestGeneratorOutput:
    """The generator's Form -> Section -> Concept output: every item still renders, in order."""

    @pytest.mark.parametrize("rendering", ["crf", "acrf"])
    def test_every_concept_item_renders(self, odm20, tmp_path, rendering):
        generator, _, _ = odm20
        odm_file = Path(generator.odm_file)
        expected = _expected_questions(odm_file)
        assert expected, "the fixture DDS should produce items"
        assert _render(odm_file, tmp_path / "html")[rendering].questions == expected
