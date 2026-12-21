"""Read and write DDS JSON files, and normalize the defects seen in committed ones.

``create_define_json.py`` writes the DDS unwrapped (the MetaDataVersion fields sit at the
JSON root), because ``MetaDataVersion`` is ``tree_root: true`` in the LinkML schema. Some
hand-assembled files wrap it as ``{"metaDataVersion": {...}}``. :func:`load_dds` accepts
either and records which it saw so :func:`save_dds` can write the same shape back.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from .provenance import strip_nulls

logger = logging.getLogger(__name__)

WRAPPER_KEY = "metaDataVersion"
# itemGroup types the CRF loader adds; every other itemGroup is a tabulation dataset
CRF_GROUP_TYPES = ("Form", "Section", "Concept")
#: the OID of the annotated CRF reference (the Define-XML profile's single DocumentReference)
ACRF_OID = "DOC.ACRF"


def load_dds(path: str | Path) -> tuple[dict[str, Any], bool]:
    """Load a DDS JSON file.

    :param path: path to the DDS JSON file
    :return: ``(metadata_version_dict, was_wrapped)``
    """
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, dict) and WRAPPER_KEY in data and isinstance(data[WRAPPER_KEY], dict):
        return data[WRAPPER_KEY], True
    return data, False


def save_dds(dds: dict[str, Any], path: str | Path, wrapped: bool = False) -> None:
    """Write a DDS JSON file in the same shape it was read in. A key whose value is ``null`` is
    left out rather than written as ``null`` (traceability W0)."""
    dds = strip_nulls(dds)
    assign_document_oids(dds)
    payload = {WRAPPER_KEY: dds} if wrapped else dds
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)


def normalize_dds(dds: dict[str, Any]) -> list[str]:
    """Repair the known defects in committed DDS files, in place.

    Fixes, in order:

    1. ``origin`` written as a dict instead of a single-element list.
    2. ``length: null`` keys, which fail schema validation as a null integer.
    3. the ``annotatedCRF`` (singular) key, renamed to the schema's ``annotatedCRFs``.
    4. ``annotatedCRFs`` written as a list: the Define-XML profile has one reference, with an OID.
    5. a code list item ``coding`` written as a one-element list: the model has one ``Coding``.
    6. a root ``conceptProperties`` list, which is not a slot of the model: a concept property
       belongs inside its concept (``ReifiedConcept.properties``). Entries a concept names by OID
       are inlined there; an empty list is dropped; one no concept names is kept and reported.
    7. ``standardOID`` on a tabulation item group: the model's key is ``standard`` (the Define
       generator reads ``standard``, so the dataset's StandardOID was lost).
    8. an ``observationClass`` name written with a hyphen (``SPECIAL-PURPOSE``, the CDISC
       Library's class title upper-cased): Define-XML 2.1 names the class ``SPECIAL PURPOSE``.

    A null ``studyName`` is *reported* but not repaired here — repairing it means
    recomputing every OID, which :func:`loaders.common.usdm_study.study_header` does
    because it needs the USDM.

    :param dds: the DDS MetaDataVersion dict, modified in place
    :return: list of human-readable descriptions of what was changed
    """
    changes: list[str] = []

    for group in dds.get("itemGroups") or []:
        for item in all_items(group):
            if isinstance(item.get("origin"), dict):
                item["origin"] = [item["origin"]]
                changes.append(f"origin dict -> list on {item.get('OID')}")
            if "length" in item and item["length"] is None:
                del item["length"]
                changes.append(f"dropped null length on {item.get('OID')}")

    if "annotatedCRF" in dds and "annotatedCRFs" not in dds:
        dds["annotatedCRFs"] = dds.pop("annotatedCRF")
        changes.append("annotatedCRF -> annotatedCRFs")
    if isinstance(dds.get("annotatedCRFs"), list):
        acrf = annotated_crf(dds)
        if acrf is None:
            del dds["annotatedCRFs"]
            dds.pop("annotatedCRF", None)
        else:
            set_annotated_crf(dds, acrf)
            changes.append("annotatedCRFs list -> one reference")

    for codelist in dds.get("codeLists") or []:
        repaired = 0
        for term in codelist.get("codeListItems") or []:
            coding = term.get("coding") if isinstance(term, dict) else None
            if isinstance(coding, list) and len(coding) <= 1:
                if coding:
                    term["coding"] = coding[0]
                else:
                    del term["coding"]
                repaired += 1
        if repaired:
            changes.append(f"{repaired} code list item coding list(s) -> object in {codelist.get('OID')}")

    if "conceptProperties" in dds:
        changes.extend(_inline_concept_properties(dds))

    renamed = 0
    for group in dds.get("itemGroups") or []:
        if isinstance(group, dict) and "standardOID" in group:
            value = group.pop("standardOID")
            if value and not group.get("standard"):
                group["standard"] = value
            renamed += 1
    if renamed:
        changes.append(f"standardOID -> standard on {renamed} item group(s)")

    classes = 0
    for group in dds.get("itemGroups") or []:
        oc = group.get("observationClass") if isinstance(group, dict) else None
        if isinstance(oc, dict) and "-" in str(oc.get("name") or ""):
            oc["name"] = str(oc["name"]).replace("-", " ")
            classes += 1
    if classes:
        changes.append(f"observationClass name with '-' -> ' ' on {classes} item group(s)")

    if not dds.get("studyName") or dds.get("studyName") == "None":
        changes.append("studyName is null/None; OIDs contain 'None' (recompute from USDM)")

    return changes


def _inline_concept_properties(dds: dict[str, Any]) -> list[str]:
    """Move the root ``conceptProperties`` into the concepts that name them (fix 6)."""
    roots = [p for p in dds.get("conceptProperties") or [] if isinstance(p, dict)]
    by_oid = {p.get("OID"): p for p in roots if p.get("OID")}
    used: set[str] = set()
    for concept in dds.get("concepts") or []:
        if not isinstance(concept, dict):
            continue
        properties = concept.get("properties") or []
        for i, prop in enumerate(properties):
            if isinstance(prop, str) and prop in by_oid:
                properties[i] = by_oid[prop]
                used.add(prop)
    left = [p for p in roots if p.get("OID") not in used]
    if left:
        dds["conceptProperties"] = left
        return [f"{len(left)} root conceptProperties no concept names (not a DDS slot; kept)"]
    del dds["conceptProperties"]
    return [f"root conceptProperties inlined into their concepts ({len(used)})" if used
            else "dropped empty root conceptProperties"]


def assign_document_oids(dds: dict[str, Any]) -> None:
    """Give every document reference that lacks one an OID (the model's DocumentReference
    requires it): an origin's ``DR.<item OID>``, a method's ``DR.<method OID>``, numbered when
    the owner has several. Deterministic, so a re-run writes the same OIDs."""
    taken: set[str] = set()

    def collect(node: Any) -> None:
        if isinstance(node, dict):
            if isinstance(node.get("OID"), str):
                taken.add(node["OID"])
            for value in node.values():
                collect(value)
        elif isinstance(node, list):
            for value in node:
                collect(value)

    collect(dds)

    def name(owner: str, references: list[dict[str, Any]]) -> None:
        missing = [r for r in references if isinstance(r, dict) and not r.get("OID")]
        for n, reference in enumerate(missing, start=1):
            base = f"DR.{owner}" + (f".{n}" if len(missing) > 1 else "")
            oid, k = base, 2
            while oid in taken:
                oid, k = f"{base}.{k}", k + 1
            taken.add(oid)
            reference["OID"] = oid

    for group in dds.get("itemGroups") or []:
        for item in all_items(group) if isinstance(group, dict) else []:
            references = [d for o in item.get("origin") or [] if isinstance(o, dict)
                          for d in o.get("documents") or []]
            references += [d for o in item.get("origin") or [] if isinstance(o, dict)
                           for s in o.get("sourceItems") or [] if isinstance(s, dict)
                           for d in s.get("document") or []]
            if references and item.get("OID"):
                name(item["OID"], references)
    for method in dds.get("methods") or []:
        if isinstance(method, dict) and method.get("documents") and method.get("OID"):
            name(method["OID"], method["documents"])


def annotated_crf(dds: dict[str, Any]) -> dict[str, Any] | None:
    """The annotated CRF reference, whether ``annotatedCRFs`` holds one object (the Define-XML
    profile's shape) or a list (the shape written before), or the legacy singular key."""
    for key in ("annotatedCRFs", "annotatedCRF"):
        value = dds.get(key)
        if isinstance(value, dict):
            return value
        if isinstance(value, list):
            return next((v for v in value if isinstance(v, dict)), None)
    return None


def set_annotated_crf(dds: dict[str, Any], entry: dict[str, Any]) -> dict[str, Any]:
    """Write the annotated CRF reference as one object with an OID."""
    entry = {"OID": entry.get("OID") or ACRF_OID, **{k: v for k, v in entry.items() if k != "OID"}}
    dds.pop("annotatedCRF", None)
    dds["annotatedCRFs"] = entry
    return entry


def all_items(group: dict[str, Any]) -> list[dict[str, Any]]:
    """Every item in an itemGroup, including those nested in its slices."""
    items = list(group.get("items") or [])
    for sl in group.get("slices") or []:
        items.extend(all_items(sl))
    return items


def define_items(dds: dict[str, Any]) -> dict[str, tuple[str, str, dict[str, Any], str | None]]:
    """OID -> (dataset, variable, item dict, ValueListDef OID or None) for every Define item.

    Define items are the ``items`` of tabulation itemGroups and of their ``ValueList`` slices;
    the CRF's Form/Section/Concept groups are skipped. The first item with an OID wins.
    """
    found: dict[str, tuple[str, str, dict[str, Any], str | None]] = {}
    for group in dds.get("itemGroups") or []:
        if group.get("type") in CRF_GROUP_TYPES:
            continue
        dataset = group.get("domain") or group.get("name")
        for item in group.get("items") or []:
            if item.get("OID"):
                found.setdefault(item["OID"], (dataset, item.get("name"), item, None))
        for slice_ in group.get("slices") or []:
            if slice_.get("type") != "ValueList":
                continue
            for item in slice_.get("items") or []:
                if item.get("OID"):
                    found.setdefault(item["OID"], (dataset, item.get("name"), item, slice_.get("OID")))
    return found


def find_by_oid(objects: list[dict[str, Any]], oid: str) -> dict[str, Any] | None:
    """Return the first object whose ``OID`` matches, or ``None``."""
    for obj in objects:
        if obj.get("OID") == oid:
            return obj
    return None
