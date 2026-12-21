"""Build DDS Items for CRF fields.

Each CRF specialization row becomes one DDS Item under ``IT.CRF.<crf_item>``. CDASHIG
supplies the prose the specialization leaves blank (definition, completion instructions,
implementation and mapping notes); the specialization stays authoritative for anything it
does fill in.

Items are deduplicated by OID because a ``crf_item`` such as ``VSDAT`` is shared by every
concept on the form. A genuine conflict — same OID, different question or data type —
is reported rather than silently resolved.
"""
from __future__ import annotations

import logging
from typing import Any

from ..constants import (BC_SYSTEM, CDISC_ORG_SYSTEM, CRF_ITEM_OID_PREFIX, DATATYPE_MAP,
                         ORIGIN_COLLECTED, ORIGIN_DERIVED, ORIGIN_PROTOCOL, PLACEHOLDER,
                         YES_NO, generate_oid)
from ..sources.crf_specializations import CrfGroup, CrfItem
from . import refs as R
from . import sdtm_links

logger = logging.getLogger(__name__)

UNITS_SUFFIXES = ("ORRESU", "ORRESU_STD", "STRESU")
RESULT_SUFFIXES = ("ORRES", "STRESN", "STRESC")


class ItemBuilder:
    """Accumulates DDS Items across every CRF group processed."""

    def __init__(self, cdashig: Any, codelists: Any,
                 sdtm_item_oids: set[str] | None = None,
                 define_index: sdtm_links.DefineIndex | None = None,
                 refs: R.Refs | None = None) -> None:
        """
        :param cdashig: a :class:`CdashigSource`
        :param codelists: a :class:`CodeListBuilder`
        :param sdtm_item_oids: OIDs of the Define-side items already in the DDS, used to
            resolve ``crfSdtmTarget.items`` references to real targets
        :param define_index: the Define items, value lists and where clauses of the input
            DDS; without it no ``crfSdtmTarget.links`` are written
        :param refs: builds the ``implements`` references; without it only those to declared
            standards (the CDASHIG fields) are written
        """
        self.cdashig = cdashig
        self.codelists = codelists
        self.sdtm_item_oids = sdtm_item_oids or set()
        self.define_index = define_index
        self.refs = refs or R.Refs()
        #: targets that need a person: {"item", "annotation", "target", "reason"}
        self.mapping_review: list[dict[str, str]] = []
        #: annotation variables replaced by the CDASHIG mapping target
        self.corrections: list[str] = []
        self.items: dict[str, dict[str, Any]] = {}
        self.conflicts: list[str] = []
        self.placeholders: set[str] = set()
        #: OID -> the CRF group that first defined it, for conflict messages.
        self.first_group: dict[str, str] = {}
        #: OID -> whether the stored question came from the specialization ("spec") or
        #: was filled in from CDASHIG ("cdashig"). Two spec-authored questions that
        #: disagree are a real conflict; a spec one and a CDASHIG one are not.
        self.question_source: dict[str, str] = {}
        #: OIDs of shared items whose concepts name different conceptProperties
        self._ambiguous_property: set[str] = set()
        self._usdm_properties: list[dict[str, str]] = []

    def build_group_items(self, group: CrfGroup,
                          property_by_dec: dict[str, str] | None = None,
                          usdm_properties: list[dict[str, str]] | None = None
                          ) -> list[dict[str, Any]]:
        """Build every item of a CRF group, in order.

        ``ItemGroup.items`` is ``inlined_as_list`` in the DDS model, so the returned
        dicts are inlined into the Concept group. An item shared by several concepts
        therefore appears once per concept; the generator deduplicates ItemDefs by OID
        when it emits them, the same way the Define generator handles value-list slices.

        :param property_by_dec: this concept's DEC C-code -> conceptProperty OID
        :param usdm_properties: this concept's USDM biomedical concept properties, as
            ``{"id", "name", "dec"}``; each field implements the one it collects
        """
        property_by_dec = property_by_dec or {}
        self._usdm_properties = usdm_properties or []
        built: list[dict[str, Any]] = []
        units_by_base = self._units_index(group)
        for spec_item in group.items:
            item = self._build(spec_item, group, units_by_base, property_by_dec)
            self._record_review(item)
            built.append(item)
        return built

    @staticmethod
    def _units_index(group: CrfGroup) -> dict[str, str]:
        """Map a result variable's base name to the sibling unit item's OID.

        ``SYSBP_VSORRES`` pairs with ``SYSBP_VSORRESU``: the unit item's name is the
        result item's name plus ``U``.
        """
        by_name = {i.crf_item: i for i in group.items}
        index: dict[str, str] = {}
        for item in group.items:
            if not any(item.crf_item.endswith(s) for s in RESULT_SUFFIXES):
                continue
            unit = by_name.get(item.crf_item + "U")
            if unit is not None:
                index[item.crf_item] = generate_oid([CRF_ITEM_OID_PREFIX, unit.crf_item])
        return index

    def _build(self, spec: CrfItem, group: CrfGroup, units_by_base: dict[str, str],
               property_by_dec: dict[str, str]) -> dict[str, Any]:
        oid = generate_oid([CRF_ITEM_OID_PREFIX, spec.crf_item])
        field = self.cdashig.lookup(group.domain, spec.variable_name, group.scenario)
        item = self._assemble(oid, spec, group, field, units_by_base, property_by_dec)

        source = "spec" if spec.question_text else "cdashig"

        existing = self.items.get(oid)
        if existing is None:
            self.items[oid] = item
            self.first_group[oid] = group.crf_group_id
            self.question_source[oid] = source
            # The same dict object is inlined into every concept that collects this
            # item, so a later merge is visible from all of them.
            return item

        # The same crf_item is reused across concepts of a domain (every Vital Signs
        # concept collects VSDAT). Most repeats differ only in that one row leaves a
        # field blank, so complementary definitions are merged into the shared item.
        if self._reconcilable(existing, item, oid, source):
            self._merge(existing, item)
            # A specialization-authored question outranks one filled in from CDASHIG.
            if source == "spec" and self.question_source.get(oid) == "cdashig":
                if item.get("question"):
                    existing["question"] = item["question"]
                    self.question_source[oid] = "spec"
            return existing

        # A genuine disagreement means these are different fields wearing the same CDASH
        # name. Give this one a concept-scoped OID rather than silently showing the wrong
        # question on the form, and record it in the run summary.
        scoped_oid = generate_oid([CRF_ITEM_OID_PREFIX, group.crf_group_id, spec.crf_item])
        self.conflicts.append(
            f"{oid}: {group.crf_group_id} disagrees with "
            f"{self.first_group.get(oid, '?')}; emitted separately as {scoped_oid}"
        )
        if scoped_oid not in self.items:
            item["OID"] = scoped_oid
            self.items[scoped_oid] = item
            self.first_group[scoped_oid] = group.crf_group_id
        return self.items[scoped_oid]

    def _reconcilable(self, existing: dict[str, Any], candidate: dict[str, Any],
                      oid: str, source: str) -> bool:
        """True when two definitions of one OID can be merged rather than split.

        They can when neither states a *different* non-empty value for the fields that
        change how the answer is stored. Two exceptions keep this from splitting fields
        that are plainly the same:

        * ``prompt`` is a short display label that sources word differently ("(Date)" vs
          "Date of Assessment") for one field, so it never triggers a split.
        * a ``question`` only counts as disagreeing when **both** wordings were authored
          in the specialization. One spec wording against a CDASHIG fallback is the same
          question phrased by two sources, not two questions.
        """
        for key in ("dataType", "codeList", "unitsItem"):
            left, right = existing.get(key), candidate.get(key)
            if left in (None, "", PLACEHOLDER) or right in (None, "", PLACEHOLDER):
                continue
            if left != right:
                return False

        # A prefilled value, or the Define items a field populates, belong to one concept:
        # DSDECOD is prefilled ADVERSE EVENT on one disposition concept and collected on
        # another, and links to a different value-level item per DSCAT. Merging them would
        # show the first concept's value on every form and send its pages to the wrong
        # Define item.
        if existing.get("preSpecifiedValue") != candidate.get("preSpecifiedValue"):
            return False
        if (existing.get("crfSdtmTarget") or {}).get("links") != \
                (candidate.get("crfSdtmTarget") or {}).get("links"):
            return False

        left, right = existing.get("question"), candidate.get("question")
        if (left not in (None, "", PLACEHOLDER) and right not in (None, "", PLACEHOLDER)
                and left != right
                and source == "spec" and self.question_source.get(oid) == "spec"):
            return False
        return True

    def _merge(self, existing: dict[str, Any], candidate: dict[str, Any]) -> None:
        """Fill fields the existing definition leaves empty from the candidate.

        A field shared by several concepts (every vital signs concept collects VSDAT) implements
        each concept's property, so ``implements`` is the union; its single ``conceptProperty``
        is dropped when the concepts disagree, rather than naming the first concept's property
        for all of them.
        """
        for ref in candidate.get("implements") or []:
            R.add(existing, ref)
        if existing.get("conceptProperty") and candidate.get("conceptProperty") \
                and existing["conceptProperty"] != candidate["conceptProperty"]:
            del existing["conceptProperty"]
            self._ambiguous_property.add(existing["OID"])
        for key, value in candidate.items():
            if key in ("OID", "implements") or value in (None, "", [], {}):
                continue
            if key == "conceptProperty" and existing["OID"] in self._ambiguous_property:
                continue
            current = existing.get(key)
            if current in (None, "", [], {}, PLACEHOLDER):
                existing[key] = value
                if key == "question":
                    self.placeholders.discard(existing["OID"])

    def _assemble(self, oid: str, spec: CrfItem, group: CrfGroup, field: dict[str, Any],
                  units_by_base: dict[str, str],
                  property_by_dec: dict[str, str]) -> dict[str, Any]:
        derived = YES_NO.get(spec.derived_variable.upper(), False)
        hidden = YES_NO.get(spec.display_hidden.upper(), False)
        mandatory = YES_NO.get(spec.mandatory_variable.upper(), False)

        item: dict[str, Any] = {
            "OID": oid,
            "name": spec.crf_item,
            "mandatory": mandatory,
            "dataType": DATATYPE_MAP.get(spec.data_type.lower(), "text"),
        }

        label = field.get("label") or spec.prompt or spec.variable_name
        if label:
            item["description"] = label

        # Question and prompt are kept distinct even when only one is populated. Copying
        # a prompt into the question field would make two rows that merely fill different
        # columns of the same field look like two different fields.
        question = spec.question_text or field.get("questionText")
        prompt = spec.prompt or field.get("prompt")
        if question:
            item["question"] = question
        if prompt:
            item["prompt"] = prompt
        if not question and not prompt:
            item["question"] = PLACEHOLDER
            self.placeholders.add(oid)

        instructions = spec.completion_instructions or field.get("completionInstructions")
        if instructions:
            item["crfCompletionInstructions"] = instructions
        if field.get("definition"):
            item["definition"] = field["definition"]
        if field.get("implementationNotes"):
            item["implementationNotes"] = field["implementationNotes"]
        if field.get("mappingInstructions"):
            item["mappingInstructions"] = field["mappingInstructions"]
        if derived and spec.derivation_description:
            item["cdiscNotes"] = spec.derivation_description

        if spec.length:
            try:
                item["length"] = int(spec.length)
            except ValueError:
                pass
        if spec.significant_digits:
            try:
                item["significantDigits"] = int(spec.significant_digits)
            except ValueError:
                pass

        codelist_oid = self.codelists.codelist_for(spec, group)
        if codelist_oid:
            item["codeList"] = codelist_oid

        units_oid = units_by_base.get(spec.crf_item)
        if units_oid:
            item["unitsItem"] = units_oid

        if spec.prepopulated_term:
            item["preSpecifiedValue"] = spec.prepopulated_term
            if spec.prepopulated_code:
                item["crfPrepopulatedCoding"] = {
                    "code": spec.prepopulated_code,
                    "codeSystem": CDISC_ORG_SYSTEM,
                    "decode": spec.prepopulated_term,
                }

        item["origin"] = [self._origin(spec, derived)]

        if spec.dec_id:
            item["coding"] = [{"code": spec.dec_id, "codeSystem": CDISC_ORG_SYSTEM}]
            concept_property = property_by_dec.get(spec.dec_id)
            if concept_property:
                item["conceptProperty"] = concept_property

        if spec.variable_name:
            item["aliases"] = [{"context": "CDASH", "name": spec.variable_name}]

        sdtm_target = self._sdtm_target(oid, spec, group, field)
        if sdtm_target:
            item["crfSdtmTarget"] = sdtm_target

        # what the field implements: its CDASHIG field, and the property of its concept's USDM
        # biomedical concept that it collects
        prop = self._usdm_property(spec, sdtm_target or {})
        R.add(item, self.refs.cdashig_field(field, group.domain, spec.variable_name),
              self.refs.usdm(prop.get("id"), prop.get("name")) if prop else None)

        if spec.selection_type:
            item["crfSelectionType"] = spec.selection_type
        if hidden:
            item["crfDisplayHidden"] = True
        if derived:
            item["crfDerived"] = True

        return item

    def _usdm_property(self, spec: CrfItem, target: dict[str, Any]) -> dict[str, str] | None:
        """The concept's USDM property this field collects: the one with the field's DEC code,
        the first SDTM target variable breaking a tie (a concept can use one DEC twice, as
        CMDOSE and CMDOSTXT both use C83221); else the one named like that target variable."""
        if not self._usdm_properties:
            return None
        variables = [link.get("variable") for link in target.get("links") or []] + \
            list(target.get("variables") or [])
        primary = next((v for v in variables if v), spec.variable_name)
        by_dec = [p for p in self._usdm_properties if spec.dec_id and p.get("dec") == spec.dec_id]
        if len(by_dec) == 1:
            return by_dec[0]
        named = [p for p in (by_dec or self._usdm_properties) if p.get("name") == primary]
        return named[0] if len(named) == 1 else None

    @staticmethod
    def _origin(spec: CrfItem, derived: bool) -> dict[str, str]:
        if derived:
            return dict(ORIGIN_DERIVED)
        if spec.prepopulated_term:
            return dict(ORIGIN_PROTOCOL)
        return dict(ORIGIN_COLLECTED)

    def _sdtm_target(self, oid: str, spec: CrfItem, group: CrfGroup,
                     field: dict[str, Any]) -> dict[str, Any] | None:
        """The item's ``crfSdtmTarget``: annotation, variables, links and mapping code.

        The annotation is checked against CDASHIG's structured mapping targets first: a
        target variable that is neither a Library target nor a variable of the Define
        dataset (AESTDAT, a CDASH name) is replaced by the single Library target. Targets
        that cannot be linked to exactly one Define item are kept for ``mappingReview``
        under the private key ``_review``, which :meth:`_record_review` pops.
        """
        if not spec.sdtm_annotation and not spec.sdtm_target_variable:
            return None
        annotation_text = spec.sdtm_annotation
        variables = list(spec.sdtm_target_variable)
        annotation = sdtm_links.parse_annotation(annotation_text)
        library = sdtm_links.library_targets(field)
        instructions = field.get("mappingInstructions")
        review: list[dict[str, str]] = []

        if self.define_index is not None and len(library) == 1:
            for target in annotation.targets:
                dataset = sdtm_links.target_dataset(target, group.domain, self.define_index)
                if (target.qnam is None and target.variable not in library
                        and not self.define_index.has_variable(dataset, target.variable)):
                    annotation_text = sdtm_links.replace_variable(
                        annotation_text, target.variable, library[0])
                    variables = [library[0] if v == target.variable else v for v in variables]
                    message = (f"{oid}: {target.variable} -> {library[0]} "
                               "(CDASHIG sdtmigDatasetMappingTargets)")
                    if message not in self.corrections:
                        self.corrections.append(message)
                        logger.info("corrected SDTM annotation %s", message)
            annotation = sdtm_links.parse_annotation(annotation_text)

        if (field and not library and annotation.targets
                and sdtm_links.classify_instructions(instructions) == sdtm_links.NOT_SUBMITTED):
            review.append({"annotation": annotation_text, "target": "",
                           "reason": "CDASHIG says this field does not map to an SDTMIG "
                                     "variable, but the annotation names targets"})

        target_dict: dict[str, Any] = {}
        if annotation_text:
            target_dict["annotation"] = annotation_text
        if variables:
            target_dict["variables"] = variables
            resolved = [
                item_oid for item_oid in
                (generate_oid(["IT", group.domain, v]) for v in variables)
                if item_oid in self.sdtm_item_oids
            ]
            if resolved:
                target_dict["items"] = resolved

        if self.define_index is not None:
            context = {k: v for k, v in self.group_context(group).items()
                       if k != spec.variable_name}
            links = []
            for target in annotation.targets:
                dataset = sdtm_links.target_dataset(target, group.domain, self.define_index)
                link = self.define_index.link(dataset or "", target.variable, target.conditions,
                                              context, group.vlm_group_id or None)
                links.append(link.as_dict())
                if link.item is None:
                    review.append({"annotation": annotation_text,
                                   "target": f"{dataset}.{target.variable}",
                                   "reason": link.basis})
            if links:
                target_dict["links"] = links

        mapping = spec.sdtm_mapping if spec.sdtm_mapping in sdtm_links.MAPPING_CODES else \
            sdtm_links.mapping_type(spec.variable_name, annotation, library, instructions)
        if mapping:
            target_dict["mapping"] = mapping
        if review:
            target_dict["_review"] = review
        return target_dict or None

    def group_context(self, group: CrfGroup) -> dict[str, str]:
        """The values a concept prefills, as SDTM variable -> value (LBSPEC -> URINE).

        A prefilled row's own annotation names the variable; its value is the annotated
        ``VAR = VALUE`` or else the prepopulated term.
        """
        context: dict[str, str] = {}
        for spec in group.items:
            if not spec.prepopulated_term:
                continue
            for target in sdtm_links.parse_annotation(spec.sdtm_annotation).targets:
                if target.conditions or target.qnam:
                    continue
                context.setdefault(target.variable, target.value or spec.prepopulated_term)
        return context

    def _record_review(self, item: dict[str, Any]) -> None:
        """Move an item's pending review entries into :attr:`mapping_review`, once each."""
        pending = (item.get("crfSdtmTarget") or {}).pop("_review", None) or []
        for entry in pending:
            entry = {"item": item["OID"], **entry}
            if entry not in self.mapping_review:
                self.mapping_review.append(entry)

    def as_list(self) -> list[dict[str, Any]]:
        """Every distinct Item built."""
        return list(self.items.values())

    def by_oid(self, oid: str) -> dict[str, Any] | None:
        return self.items.get(oid)
