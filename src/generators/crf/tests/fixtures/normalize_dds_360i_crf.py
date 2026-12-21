"""Normalize dds-360i-crf.json in place to the DDS traceability shapes (handoff, fixture findings).

Shape fixes only: the content and ids stay as the CRF loader wrote them at DDE revision 7559127,
until the fixture is regenerated against the current USDM file (its ids match the USDM file at
f7b597c). What it changes:

* code list item ``coding`` as one object, not a one-element list;
* the retired slots become ``implements`` references, each naming a declared input: a form's
  ``crfActivityRef`` (its USDM activity), a concept's ``crfSpecializationRef`` (its CDISC Library
  CRF specialization, its biomedical concept and SDTM dataset specialization, its USDM concept);
  the form-level ``profile`` goes (the root carries the claims);
* a prefilled (Protocol) field implements its concept's USDM element (rule MP-06), as the CRF
  loader now writes it when no USDM property of the concept matched the field;
* a study event's inline ``occurrence`` becomes a ``timing`` alias with the same text the CRF
  generator wrote from it (so its output does not change), and the event implements its USDM
  encounter;
* ``crfSdtmTarget.links[].item: null`` loses the key, and every other null goes;
* ``annotatedCRFs`` becomes one reference with an OID;
* the CDASH code lists name the standard they were built from (STD.CDASHCT), so the Define view
  of the instance does not keep a CDASH standard it cannot hold;
* ``implementsConcept`` and ``conceptProperty`` leave the tabulation dataset IG.VS (both have
  maximum cardinality 0 in the Define-XML profile);
* the root gets the provenance header both profiles require: ``creationDateTime``,
  ``defineVersion``, ``version``, ``href``, the SDTM and CRF claims, ``inputs`` (the USDM file at
  f7b597c with its checksum, the CRF specializations, CDASHIG, the CDASH and SDTM CT packages,
  SDTMIG and COSMoS) and ``generation`` (the CRF loader run and this normalization).

``SDTMItemOIDs`` aliases are kept: the instance holds both stages, and ``dds split`` should strip
them when it splits the eCRF out. Lengths, conceptProperty values and USDM ids are content and are
left for the regeneration.

Run once from the repository root: ``python src/generators/crf/tests/fixtures/normalize_dds_360i_crf.py``.
Running it again changes nothing.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

FIXTURE = Path(__file__).with_name("dds-360i-crf.json")
SRC = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(SRC))

from loaders.common import provenance  # noqa: E402
from loaders.common.dds_io import set_annotated_crf  # noqa: E402

LIB = provenance.LIBRARY_BASE
USDM_HREF = "data/protocols/NCT01797120/NCT01797120-latest.json"
USDM_REVISION = "f7b597c"
USDM_SHA256 = "sha256:a0168339e0990bfa6766acd3a123bc3c754904938be175f7a2b54a29d1609f82"
FIXTURE_REVISION = "7559127"
CREATED = "2026-10-25T18:54:13+00:00"     # the commit that last wrote the fixture
CRF_SYSTEM = f"{LIB}/mdr/specializations/crf/specializations"
BC_SYSTEM = f"{LIB}/mdr/bc/biomedicalconcepts"

INPUTS = [
    {"OID": "IN.USDM", "name": f"USDM study design (SOA Workbench), the file at DDE revision {USDM_REVISION}",
     "type": "USDM", "version": "4.0", "href": f"{USDM_HREF}@{USDM_REVISION}", "checksum": USDM_SHA256},
    {"OID": "IN.LIB.CRF", "name": "CDISC CRF specializations", "type": "CRF Specialization",
     "version": "2025-12-31", "href": "data/crf_specializations/cdisc_crf_specializations_draft.csv"},
    {"OID": "IN.LIB.CDASHIG", "name": "CDASHIG", "type": "CDISC Library", "version": "2.3",
     "href": f"{LIB}/mdr/cdashig/2-3"},
    {"OID": "IN.CT.CDASH", "name": "CDISC/NCI CDASH Controlled Terminology", "type": "Controlled Terminology",
     "version": "2026-03-27", "href": f"{LIB}/mdr/ct/packages/cdashct-2026-03-27"},
    {"OID": "IN.LIB.SDTMIG", "name": "SDTMIG", "type": "CDISC Library", "version": "3.4",
     "href": f"{LIB}/mdr/sdtmig/3-4", "standard": "STD.SDTMIG"},
    {"OID": "IN.COSMOS", "name": "CDISC COSMoS biomedical concepts and SDTM dataset specializations",
     "type": "COSMoS", "version": "v2", "href": f"{LIB}/cosmos/v2"},
]
GENERATION = [
    {"OID": "GEN.DDE.CRF", "tool": f"{provenance.TOOL} CRF loader (crf_loader.py)", "toolVersion": "unreleased",
     "toolRevision": FIXTURE_REVISION, "used": ["IN.USDM", "IN.LIB.CRF", "IN.LIB.CDASHIG", "IN.CT.CDASH"],
     "targetProfile": provenance.CRF_CLAIM},
    {"OID": "GEN.DDE.FIXTURE", "tool": f"{provenance.TOOL} fixture normalization (normalize_dds_360i_crf.py)",
     "toolVersion": "unreleased", "used": ["IN.USDM", "IN.LIB.CRF", "IN.COSMOS"],
     "informedBy": ["GEN.DDE.CRF"]},
]


def normalize(doc: dict) -> dict:
    doc = provenance.strip_nulls(doc)
    doc.setdefault("creationDateTime", CREATED)
    doc.setdefault("defineVersion", "2.1.0")
    provenance.set_identity(doc, "0.1.0", "dds-360i-crf.json")
    doc["profile"] = [provenance.SDTM_CLAIM, provenance.CRF_CLAIM]
    doc["inputs"] = INPUTS
    doc["generation"] = GENERATION
    acrf = doc.get("annotatedCRFs")
    if isinstance(acrf, list) and acrf:
        set_annotated_crf(doc, acrf[0])

    for codelist in doc.get("codeLists") or []:
        if str(codelist.get("OID")).startswith("CL.CDASH.") and "standard" not in codelist:
            codelist["standard"] = "STD.CDASHCT"      # built from the CDASH CT package
        for term in codelist.get("codeListItems") or []:
            if isinstance(term.get("coding"), list):
                if term["coding"]:
                    term["coding"] = term["coding"][0]
                else:
                    del term["coding"]

    for group in doc.get("itemGroups") or []:
        if group.get("type") == "Form":
            normalize_form(group)
        elif group.get("type") not in ("Section", "Concept"):
            group.pop("implementsConcept", None)
            for _, item in provenance.walk_items([group]):
                item.pop("conceptProperty", None)

    for event in doc.get("studyEvents") or []:
        occurrence = event.pop("occurrence", None)
        timing = (occurrence or {}).get("timing") if isinstance(occurrence, dict) else None
        if isinstance(timing, dict) and timing.get("value"):
            text = " ".join(p for p in (timing.get("type"), timing.get("value"),
                                        f"({timing['label']})" if timing.get("label") else None) if p)
            aliases = event.setdefault("aliases", [])
            if not any(a.get("context") == "timing" for a in aliases):
                aliases.append({"context": "timing", "name": text})
        if event.get("crfEncounterRef"):
            usdm(event, event["crfEncounterRef"])
    return doc


def normalize_form(form: dict) -> None:
    concepts_of: dict[str, int] = {}
    for concept in provenance.walk_groups([form]):
        if concept.get("type") == "Concept":
            for oid in {i["OID"] for _, i in provenance.walk_items([concept])}:
                concepts_of[oid] = concepts_of.get(oid, 0) + 1
    activity = form.pop("crfActivityRef", None)
    form.pop("profile", None)
    if activity:
        usdm(form, activity, form.get("name"))
    for concept in provenance.walk_groups([form]):
        if concept.get("type") != "Concept":
            continue
        concept.pop("crfSpecializationRef", None)
        codes = {c.get("codeSystem"): c.get("code") for c in concept.get("coding") or []}
        if codes.get(CRF_SYSTEM):
            provenance.add_implements(concept, provenance.ref(
                f"{CRF_SYSTEM}/{codes[CRF_SYSTEM]}", input="IN.LIB.CRF",
                label=f"CRF specialization {codes[CRF_SYSTEM]}"))
        if codes.get(BC_SYSTEM):
            provenance.add_implements(concept, provenance.ref(
                f"{BC_SYSTEM}/{codes[BC_SYSTEM]}", input="IN.COSMOS", label=f"Biomedical concept {codes[BC_SYSTEM]}"))
        if codes.get(provenance.DSS_SYSTEM):
            dss = codes[provenance.DSS_SYSTEM]
            provenance.add_implements(concept, provenance.ref(
                f"{provenance.DSS_SYSTEM}/{dss}", input="IN.COSMOS", label=f"SDTM dataset specialization {dss}"))
        bc = str(concept.get("implementsConcept") or "").removeprefix("CONC.")
        if bc:
            usdm(concept, bc)
        for _, item in provenance.walk_items([concept]):
            # rule MP-06, as the CRF loader now writes it: a prefilled (Protocol) field implements
            # its concept's USDM element (a field in more than one concept is left alone)
            protocol = any(o.get("type") == "Protocol" for o in item.get("origin") or [])
            if bc and protocol and concepts_of[item["OID"]] == 1:
                usdm(item, bc)
            for link in (item.get("crfSdtmTarget") or {}).get("links") or []:
                if isinstance(link, dict) and not link.get("item"):
                    link.pop("item", None)


def usdm(element: dict, element_id: str, label: str | None = None) -> None:
    provenance.add_implements(element, provenance.ref(
        f"{USDM_HREF}@{USDM_REVISION}#{element_id}", input="IN.USDM",
        label=f"USDM {element_id}" + (f" ({label})" if label else "")))


def main() -> None:
    doc = json.loads(FIXTURE.read_text(encoding="utf-8"))
    FIXTURE.write_text(json.dumps(normalize(doc), indent=2), encoding="utf-8")
    print(f"normalized {FIXTURE}")


if __name__ == "__main__":
    main()
