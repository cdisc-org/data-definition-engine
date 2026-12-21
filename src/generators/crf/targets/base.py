"""The ODM version abstraction.

Every structural difference between ODM 1.3.2 and ODM 2.0 lives behind this surface, so
the loader classes are written once. The differences that matter:

* a Form is a ``FormDef`` in 1.3.2 and an ``ItemGroupDef Type="Form"`` in 2.0
* 1.3.2 has no Section or Concept level, so the tree is flattened and the Section
  survives as an ``Alias``
* 2.0 has native ``Prompt``/``Definition``/``CRFCompletionInstructions``/
  ``ImplementationNotes``/``CDISCNotes`` and ``Coding``; 1.3.2 expresses all of them as
  ``Alias`` with the matching context from :mod:`generators.crf.constants`
* units are ``ItemRef/@UnitsItemOID`` in 2.0 and ``MeasurementUnitRef`` plus a
  ``BasicDefinitions/MeasurementUnit`` in 1.3.2
* visits reach forms through ``Protocol/StudyEventGroupRef -> StudyEventGroupDef`` in
  2.0 and ``Protocol/StudyEventRef`` in 1.3.2
"""
from __future__ import annotations

import re
from abc import ABC, abstractmethod
from typing import Any

XLINK_URI = "http://www.w3.org/1999/xlink"
_ODM_OPEN = re.compile(r"<ODM\b")


def as_list(value: Any) -> list[Any]:
    """Normalize a DDS field that may be a single object or a list of them.

    Some DDS producers write ``coding`` and ``origin`` as a bare object where the schema
    says list. Reading defensively here means the generator can consume a DDS it did not
    write; ``loaders.common.dds_io.normalize_dds`` repairs the file itself.
    """
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def sdtm_item_oids(links: list[dict[str, Any]] | None) -> str:
    """The ``SDTMItemOIDs`` alias value: space-separated ``DATASET.VARIABLE=OID`` pairs for
    the linked targets of ``crfSdtmTarget.links`` (unlinked targets are left out)."""
    return " ".join(f"{link['dataset']}.{link['variable']}={link['item']}"
                    for link in as_list(links) if isinstance(link, dict) and link.get("item"))


#: the CDISC Library API base the DDS ``implements`` URIs start with
LIBRARY_API = "https://library.cdisc.org/api"


def crf_specialization_ref(group: dict[str, Any]) -> str | None:
    """The CDISC Library CRF specialization a Concept group comes from, as a Library path
    (``/mdr/specializations/crf/specializations/SYSBP_DENORMALIZED``, the alias text written
    before): the ``implements`` reference to it (input ``IN.LIB.CRF``, or a
    ``/specializations/crf/`` URI), or the retired ``crfSpecializationRef`` extension in a DDS
    written before it was retired."""
    for ref in as_list(group.get("implements")):
        if not isinstance(ref, dict) or not ref.get("uri"):
            continue
        uri = str(ref["uri"])
        if ref.get("input") == "IN.LIB.CRF" or "/specializations/crf/" in uri:
            return uri[len(LIBRARY_API):] if uri.startswith(LIBRARY_API + "/") else uri
    return group.get("crfSpecializationRef") or None


def event_timing(event: dict[str, Any]) -> str | None:
    """A study event's timing, as text for its ``timing`` Alias: the DDS ``timing`` alias the CRF
    loader writes, or the inline ``occurrence.timing`` of a DDS written before."""
    timing = (event.get("occurrence") or {}).get("timing")
    if isinstance(timing, dict) and timing.get("value"):
        parts = [timing.get("type") or "", timing.get("value") or ""]
        if timing.get("label"):
            parts.append(f"({timing['label']})")
        return " ".join(p for p in parts if p)
    for alias in as_list(event.get("aliases")):
        if isinstance(alias, dict) and alias.get("context") == "timing" and alias.get("name"):
            return str(alias["name"])
    return None


def require_unique_alias_contexts(element: Any) -> Any:
    """Fail when an element carries two Aliases with the same Context.

    The XSD keys Alias/@Context per element (UC-ID-1 on ItemDef, UC-IGD-4 on ItemGroupDef),
    and the generator assembles aliases from several DDS fields, so a DDS alias that
    repeats one the generator writes itself (``SDTM``, ``mappingInstructions``) would
    otherwise reach the file and fail schema validation far from its cause. ``vars()`` is
    read so an element with no Alias list is not given one (see
    ``post_processing.peek``).
    """
    seen: set[str] = set()
    for alias in vars(element).get("Alias") or []:
        context = getattr(alias, "Context", None)
        if context in seen:
            raise ValueError(f"{type(element).__name__} {getattr(element, 'OID', '')} would get "
                             f"two Alias elements with Context={context!r}")
        seen.add(context)
    return element


class OdmTarget(ABC):
    """Builds odmlib objects for one ODM version."""

    #: ODM version string, e.g. ``"2.0"``
    version: str
    #: odmlib model package name, e.g. ``"odm_2_0"``
    package: str
    #: XML namespace URI for this version
    ns_uri: str
    #: the odmlib model module
    model: Any

    #: CRF item OID -> the DDS item dict, so a target can resolve a sibling it needs
    #: (ODM 1.3.2 reads the unit value off the item that ``unitsItem`` points at).
    item_index: dict[str, dict[str, Any]] = {}

    def set_item_index(self, index: dict[str, dict[str, Any]]) -> None:
        """Give the target a lookup from item OID to the DDS item dict."""
        self.item_index = index

    #: Form OID -> the DDS Form dict, so a visit's form reference can carry the form's
    #: own Mandatory value rather than always Yes.
    form_index: dict[str, dict[str, Any]] = {}

    def set_form_index(self, index: dict[str, dict[str, Any]]) -> None:
        """Give the target a lookup from Form OID to the DDS Form dict."""
        self.form_index = index

    def form_mandatory(self, form_oid: str) -> bool:
        """The Form's ``mandatory`` flag; a form the DDS does not describe counts as mandatory."""
        return bool((self.form_index.get(form_oid) or {}).get("mandatory", True))

    # -- text -----------------------------------------------------------------
    @abstractmethod
    def translated(self, text: str, lang: str = "en") -> Any:
        """A TranslatedText carrying ``text``."""

    @abstractmethod
    def description(self, text: str, lang: str = "en") -> Any:
        """A Description wrapping one TranslatedText."""

    def alias(self, context: str, name: str) -> Any:
        """An Alias. Both versions share this shape."""
        return self.model.Alias(Context=context, Name=str(name))

    # -- document -------------------------------------------------------------
    @abstractmethod
    def odm_root(self, header: dict[str, Any]) -> Any:
        """The ODM root element."""

    @abstractmethod
    def study(self, header: dict[str, Any], lang: str) -> Any:
        """The Study element."""

    @abstractmethod
    def metadata_version(self, header: dict[str, Any], lang: str) -> Any:
        """The MetaDataVersion element."""

    @abstractmethod
    def assemble(self, header: dict[str, Any], crf_objects: dict[str, Any],
                 lang: str) -> Any:
        """Attach every built object to the document tree and return the ODM root."""

    # -- structure ------------------------------------------------------------
    @abstractmethod
    def form(self, group: dict[str, Any], child_oids: list[tuple[str, bool]],
             lang: str) -> Any:
        """A Form, referencing its children in order as ``(oid, mandatory)``."""

    @abstractmethod
    def section(self, group: dict[str, Any], child_oids: list[tuple[str, bool]],
                lang: str) -> Any | None:
        """A Section, or ``None`` when the version has no Section level."""

    @abstractmethod
    def concept(self, group: dict[str, Any], item_refs: list[Any], lang: str,
                section: dict[str, Any] | None = None) -> Any:
        """A Concept group holding the given ItemRefs."""

    @abstractmethod
    def item_def(self, item: dict[str, Any], lang: str) -> Any:
        """An ItemDef."""

    @abstractmethod
    def item_ref(self, item: dict[str, Any], order: int) -> Any:
        """An ItemRef."""

    @abstractmethod
    def codelist(self, codelist: dict[str, Any], lang: str) -> Any:
        """A CodeList with its items."""

    @abstractmethod
    def study_event(self, event: dict[str, Any], lang: str) -> Any:
        """A StudyEventDef referencing the forms collected at that visit."""

    @abstractmethod
    def protocol(self, events: list[dict[str, Any]], standards: list[dict[str, Any]],
                 crf_objects: dict[str, Any]) -> Any:
        """The Protocol, wiring in every study event and the standard aliases."""

    @abstractmethod
    def standards(self, standards: list[dict[str, Any]],
                  crf_objects: dict[str, Any]) -> Any | None:
        """Native Standards, or ``None`` when the version has no such element."""

    def measurement_unit(self, name: str, lang: str) -> Any | None:
        """A MeasurementUnit. Only ODM 1.3.2 has them."""
        return None

    # -- serialization --------------------------------------------------------
    def bind_namespaces(self, odm: Any) -> None:
        """Bind this version's namespace to the document before serializing.

        odmlib's namespace registry is process-global and the last imported model package
        wins, so a generator that can emit both versions must re-register the URI it
        means every time. Without this an ODM 2.0 document silently serializes in the
        1.3.2 namespace and fails schema validation.
        """
        import odmlib.ns_registry as NS

        NS.NamespaceRegistry(prefix="odm", uri=self.ns_uri, is_default=True, is_reset=True)
        NS.bind_document_namespaces(odm, recursive=True)

    def to_xml_string(self, odm: Any, xml_declaration: bool = True) -> str:
        """Serialize, repairing the xlink declaration odmlib omits.

        odmlib 0.2.1 writes ``Leaf/@xlink:href`` without declaring ``xmlns:xlink`` on the
        root, so the result is not well-formed. Documented in FIXES.md and reported
        upstream; drop this once odmlib declares it.
        """
        self.bind_namespaces(odm)
        xml = odm.to_xml_string(xml_declaration=xml_declaration)
        if "xlink:" in xml and "xmlns:xlink" not in xml:
            xml = _ODM_OPEN.sub(f'<ODM xmlns:xlink="{XLINK_URI}"', xml, count=1)
        return xml
