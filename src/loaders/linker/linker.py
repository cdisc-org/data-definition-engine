"""The linker (pipeline stage L, DDS traceability W6): backward lineage from the SDTM side.

The CRF loader writes forward lineage: each CRF field's ``crfSdtmTarget`` names the SDTM
variables it maps to. Define-XML and the DDS lineage rules read lineage the other way: an SDTM
item's ``origin.sourceItems`` names the items its value comes from. The linker writes that
backward lineage into a combined DDS (both stages in one instance, so every reference is a local
OID); ``dds split`` makes the linked pair of instances from its output.

* **Collected and Assigned variables.** Each CRF field becomes a source item of the Define items
  its ``crfSdtmTarget`` names (its ``links`` and its ``variables``). A variable that several
  concepts collect for different tests (VSPOS for SYSBP, DIABP and HR) is split into value-level
  items, each with a where clause on the test and its own source (rule LN-10); a variable that
  already has a value list gets its sources there. The test a concept names is read from
  structured data, never from annotation text: the value-level items coded with the concept's
  SDTM dataset specialization, then the specialization's fixed values (the concept's ``SDTM``
  aliases, such as ``VSTESTCD = SYSBP``), then the concept's biomedical concept code in the
  --TESTCD code list. The variable that states the test (VSTESTCD) is not given the fields as
  sources: the annotation uses it only as the condition (rule LN-11).
* **Origins.** Sources are added to a Collected or Assigned origin. A Protocol origin becomes
  Assigned/Sponsor (the value is assigned from the field that implies it, such as VSTEST or a unit
  printed on the form), and is reported. A field that targets a Derived item (MHENRTPT from an
  "ongoing" box) becomes its source only when the item's method binds no source of its own (a
  placeholder method), so the validator reports the method as under-specified (LN-07) rather than
  the lineage as missing; either way it is reported under ``derivedTargets``. A new value-level
  item is Assigned when its parent is Assigned or Protocol or every field is Protocol, else
  Collected. A field linked at variable level whose link names an item the instance does not hold
  is pointed at that variable (``linksRepointed``).
* **Derived variables.** Each method parameter is resolved to an item (the variable of that name
  in the item's dataset, then the domain-prefixed stem, ``ORRES`` -> ``VSORRES``, then the one
  dataset that has the variable, ``RFXSTDTC`` -> DM), and the item's Derived origin names those
  items as sources, each with the parameter it binds (``SourceItem.parameter``), so a shared method
  such as MT.SEQ binds per dataset (rule LN-07). An item is left unbound, and reported, when any
  parameter does not resolve.

Nothing a field targets is dropped silently: a target with no Define item, a value-level variable
for a concept that names no test, and an ambiguous match are reported as unmatched.
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

# Importable both as ``python linker.py`` from this directory and as ``python -m loaders.linker``
# from ``src/``.
_SRC = Path(__file__).resolve().parents[2]
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from loaders.common import dds_io, provenance  # noqa: E402
from loaders.common.patch import is_placeholder  # noqa: E402
from loaders.common.where_clauses import Where, WhereIndex, admits  # noqa: E402
from loaders.crf.constants import BC_SYSTEM, SDTM_DSS_SYSTEM  # noqa: E402,F401

logger = logging.getLogger("linker")

COLLECTED_SOURCES = ("Subject", "Investigator", "Vendor")
_ALIAS = re.compile(r"^\s*([A-Z][A-Z0-9]{1,7})\s*=\s*(.+?)\s*$")
_OID_PART = re.compile(r"[^A-Za-z0-9_-]+")

#: a concept's test: ((variable, value), ...), e.g. (("VSTESTCD", "SYSBP"),)
Key = tuple[tuple[str, str], ...]


class LinkerError(Exception):
    """The input cannot be read; nothing was written."""


@dataclass
class Request:
    """One CRF field (in one concept) that targets one SDTM variable."""
    field: dict[str, Any]
    concept: dict[str, Any]
    dataset: str
    variable: str
    key: Key | None


class Linker:
    """Writes the backward lineage of one combined DDS."""

    def __init__(self, dds_in: str, dds_out: str) -> None:
        if Path(dds_in).resolve() == Path(dds_out).resolve():
            raise LinkerError("--dds_out must differ from --dds_in: the linker always starts from the "
                              "methods loader's DDS, so a re-run links the same fields again")
        self.dds_in, self.dds_out = dds_in, dds_out
        try:
            self.dds, self.wrapped = dds_io.load_dds(dds_in)
        except (OSError, json.JSONDecodeError) as exc:
            raise LinkerError(str(exc)) from exc
        self.normalized = dds_io.normalize_dds(self.dds)
        self.started = provenance.now()
        self.changed: list[dict[str, Any]] = []
        #: a parent's origin and documents, when a new value list took the origin off it
        self._parent_origin: dict[str, list[dict[str, Any]]] = {}
        self._parent_documents: dict[str, list[dict[str, Any]]] = {}
        #: CRF field OID -> the concepts it is in (a field shared by several is one copy per concept)
        self.field_concepts: dict[str, set[str]] = {}
        #: Derived items CRF fields target: OID -> (item, origin, field OIDs)
        self.derived_targets: dict[str, tuple[dict[str, Any], dict[str, Any], list[str]]] = {}
        self.report: dict[str, Any] = {
            "linked": {}, "createdValueLevel": [], "createdValueLists": [], "createdWhereClauses": [],
            "parentOriginsDropped": [], "protocolToAssigned": [], "originsFilled": [],
            "derivedTargets": {}, "unmatched": {}, "noPages": [], "multipleSources": {},
            "linksRepointed": {},
            "derived": {"bound": {}, "kept": [], "unbound": {}},
        }

    # -- indexes ----------------------------------------------------------------
    def _index(self) -> None:
        dds = self.dds
        self.where = WhereIndex(dds)
        self.groups: dict[str, dict[str, Any]] = {}
        for group in dds.get("itemGroups") or []:
            if group.get("type") in dds_io.CRF_GROUP_TYPES:
                continue
            for key in (group.get("name"), group.get("domain")):
                if key:
                    self.groups.setdefault(str(key), group)
        self.variables: dict[tuple[str, str], dict[str, Any]] = {}
        self.value_lists: dict[tuple[str, str], dict[str, Any]] = {}
        self.dataset_of: dict[str, str] = {}
        self.code_lists = {c.get("OID"): c for c in dds.get("codeLists") or [] if isinstance(c, dict)}
        self.oids: set[str] = set()
        for group in dds.get("itemGroups") or []:
            if group.get("type") in dds_io.CRF_GROUP_TYPES:
                for element in [group, *provenance.walk_groups([group])]:
                    self.oids.add(element.get("OID"))
                for _, item in provenance.walk_items([group]):
                    self.oids.add(item.get("OID"))
                continue
            dataset = str(group.get("name") or group.get("domain"))
            self.oids.add(group.get("OID"))
            for item in group.get("items") or []:
                self.variables.setdefault((dataset, item.get("name")), item)
                self.dataset_of[item.get("OID")] = dataset
                self.oids.add(item.get("OID"))
            parents = {item.get("OID"): item.get("name") for item in group.get("items") or []}
            for slice_ in group.get("slices") or []:
                self.oids.add(slice_.get("OID"))
                if slice_.get("type") != "ValueList":
                    continue
                variable = parents.get(slice_.get("wasDerivedFrom")) or next(
                    (i.get("name") for i in slice_.get("items") or []), None)
                if variable:
                    self.value_lists.setdefault((dataset, variable), slice_)
                for item in slice_.get("items") or []:
                    self.dataset_of[item.get("OID")] = dataset
                    self.oids.add(item.get("OID"))
        for name in ("whereClauses", "conditions", "methods", "codeLists"):
            self.oids.update(e.get("OID") for e in dds.get(name) or [] if isinstance(e, dict))
        self.discriminators: dict[str, set[str]] = {}
        for (dataset, _), slice_ in self.value_lists.items():
            for item in slice_.get("items") or []:
                self.discriminators.setdefault(dataset, set()).update(
                    v for v, (comparator, _) in self.where.of(item).items() if comparator == "EQ")
        for dataset, group in self.groups.items():
            testcd = f"{group.get('domain') or dataset}TESTCD"
            if (dataset, testcd) in self.variables:
                self.discriminators.setdefault(dataset, set()).add(testcd)
        #: concept OID -> {variable: value}, the values its CRF specialization fixes
        self.fixed: dict[str, dict[str, str]] = {c.get("OID"): _fixed_values(c) for c in self._concepts()}

    # -- the concept's test -----------------------------------------------------
    def _key(self, concept: dict[str, Any], dataset: str) -> Key | None:
        """The test a concept names in a dataset, from structured data (see the module docstring)."""
        discriminators = self.discriminators.get(dataset) or set()
        if not discriminators:
            return None
        codings = [c for c in concept.get("coding") or [] if isinstance(c, dict)]
        dss_ids = set(provenance.dss_ids(concept))
        keys = set()
        for (ds, _), slice_ in self.value_lists.items():
            if ds != dataset:
                continue
            for item in slice_.get("items") or []:
                if dss_ids & set(provenance.dss_ids(item)):
                    key = _eq_key(self.where.of(item), discriminators)
                    if key:
                        keys.add(key)
        if len(keys) == 1:
            return keys.pop()
        pairs = [(v, val) for v, val in (self.fixed.get(concept.get("OID")) or {}).items()
                 if v in discriminators]
        if pairs:
            return tuple(sorted(pairs))
        group = self.groups.get(dataset) or {}
        testcd = f"{group.get('domain') or dataset}TESTCD"
        bc_codes = {c.get("code") for c in codings if c.get("codeSystem") == BC_SYSTEM}
        codelist = self.code_lists.get((self.variables.get((dataset, testcd)) or {}).get("codeList")) or {}
        for term in codelist.get("codeListItems") or []:
            coding = term.get("coding")
            codes = {c.get("code") for c in (coding if isinstance(coding, list) else [coding])
                     if isinstance(c, dict)}
            if bc_codes & codes and term.get("codedValue"):
                return ((testcd, str(term["codedValue"])),)
        return None

    # -- the CRF side -------------------------------------------------------------
    def _requests(self) -> list[Request]:
        requests: list[Request] = []
        seen: set[tuple[str, str, str, str]] = set()
        self.fields: dict[str, list[dict[str, Any]]] = {}
        for concept in self._concepts():
            dataset_default = concept.get("domain")
            for field in concept.get("items") or []:
                target = field.get("crfSdtmTarget")
                if not isinstance(target, dict) or not field.get("OID"):
                    continue
                self.fields.setdefault(field["OID"], []).append(field)
                self.field_concepts.setdefault(field["OID"], set()).add(concept.get("OID"))
                if target.get("mapping") == "not_submitted" or \
                        "NOT SUBMITTED" in str(target.get("annotation") or "").upper():
                    continue
                links = [link for link in target.get("links") or [] if isinstance(link, dict)]
                wanted: OrderedDict[str, str] = OrderedDict()
                for link in links:
                    if link.get("variable"):
                        wanted.setdefault(str(link["variable"]), str(link.get("dataset") or dataset_default or ""))
                fallback = next((str(link["dataset"]) for link in links if link.get("dataset")),
                                dataset_default or "")
                for variable in target.get("variables") or []:
                    wanted.setdefault(str(variable), fallback)
                linked = {str(link.get("variable")) for link in links if link.get("variable")}
                for variable, dataset in wanted.items():
                    key = self._key(concept, dataset)
                    if key and variable in {v for v, _ in key}:
                        if variable not in linked:
                            # the variable that states the test, listed as the concept's fixed
                            # value (VSTESTCD for VSORRES when VSTESTCD = SYSBP): the condition,
                            # not a target
                            continue
                        # a field that collects the test variable itself (a prefilled DSCAT)
                        key = tuple(p for p in key if p[0] != variable) or None
                    marker = (field["OID"], concept.get("OID"), dataset, variable)
                    if marker in seen:
                        continue
                    seen.add(marker)
                    if (dataset, variable) not in self.variables:
                        self._unmatched(field["OID"], dataset, variable,
                                        f"the Define has no {dataset}.{variable}" if dataset in self.groups
                                        else f"the Define has no {dataset or '(unknown)'} dataset")
                        continue
                    requests.append(Request(field, concept, dataset, variable, key))
        return requests

    def _concepts(self) -> list[dict[str, Any]]:
        forms = [g for g in self.dds.get("itemGroups") or [] if g.get("type") == "Form"]
        return [g for g in provenance.walk_groups(forms) if g.get("type") == "Concept"]

    # -- linking ------------------------------------------------------------------
    def process(self) -> dict[str, Any]:
        self._index()
        by_variable: OrderedDict[tuple[str, str], list[Request]] = OrderedDict()
        for request in self._requests():
            by_variable.setdefault((request.dataset, request.variable), []).append(request)
        for (dataset, variable), requests in by_variable.items():
            self._link_variable(dataset, variable, requests)
        self._bind_derived()
        self._link_derived_targets()
        return self.dds

    def _link_variable(self, dataset: str, variable: str, requests: list[Request]) -> None:
        parent = self.variables[(dataset, variable)]
        value_list = self.value_lists.get((dataset, variable))
        # value-level when the variable has a value list, or when two different fields collect
        # it for different tests (one field shared by several concepts, such as VSDAT, is one
        # source: it stays at variable level)
        self._extend_keys(dataset, variable, requests)
        keys_by_field: dict[str, set[Key]] = {}
        for r in requests:
            if r.key:
                keys_by_field.setdefault(r.field["OID"], set()).add(r.key)
        distinct_tests = len(set().union(*keys_by_field.values())) if keys_by_field else 0
        targets: OrderedDict[str, tuple[dict[str, Any], list[Request]]] = OrderedDict()
        if value_list is None and (len(keys_by_field) < 2 or distinct_tests < 2):
            targets[parent["OID"]] = (parent, requests)
            for request in requests:
                self._repoint_dangling(request, parent)
        else:
            for request in requests:
                if not request.key:
                    self._unmatched(request.field["OID"], dataset, variable,
                                    f"{dataset}.{variable} has value-level items, but concept "
                                    f"{request.concept.get('OID')} names no test")
                    continue
                item = self._value_level_item(dataset, variable, parent, request)
                if item is None:
                    continue
                targets.setdefault(item["OID"], (item, []))[1].append(request)
                self._point_links(request, parent, item)
        for oid, (item, reqs) in targets.items():
            self._add_sources(item, reqs, parent if item is not parent else None)
            self.report["linked"][oid] = sorted({r.field["OID"] for r in reqs})

    def _extend_keys(self, dataset: str, variable: str, requests: list[Request]) -> None:
        """When different fields collect ``variable`` for the same test (three DS dates, all
        DSCAT = PROTOCOL MILESTONE), tell them apart by the other values their concepts fix and
        that differ between them (DSDECOD = INFORMED CONSENT OBTAINED, RANDOMIZED, ...)."""
        by_key: dict[Key, list[Request]] = {}
        for r in requests:
            if r.key:
                by_key.setdefault(r.key, []).append(r)
        for key, group in by_key.items():
            if len({r.field["OID"] for r in group}) < 2:
                continue
            fixed = [self.fixed.get(r.concept.get("OID")) or {} for r in group]
            shared = set.intersection(*(set(f) for f in fixed)) - {v for v, _ in key} - {variable}
            differing = sorted(v for v in shared if (dataset, v) in self.variables
                               and len({f[v] for f in fixed}) > 1)
            if not differing:
                continue
            for r, f in zip(group, fixed):
                r.key = tuple(sorted(key + tuple((v, f[v]) for v in differing)))

    def _value_level_item(self, dataset: str, variable: str, parent: dict[str, Any],
                          request: Request) -> dict[str, Any] | None:
        """The value-level item of ``variable`` for the request's test: the one its link names,
        else the one whose where clause admits the test, else a new one."""
        value_list = self.value_lists.get((dataset, variable))
        candidates = list((value_list or {}).get("items") or [])
        linked = {link.get("item") for link in (request.field.get("crfSdtmTarget") or {}).get("links") or []
                  if isinstance(link, dict) and link.get("variable") == variable}
        admitted = [i for i in candidates if _admits(self.where.of(i), request.key)]
        named = [i for i in admitted if i.get("OID") in linked]
        if len(named) == 1:
            return named[0]
        if len(admitted) == 1:
            return admitted[0]
        if len(admitted) > 1:
            self._unmatched(request.field["OID"], dataset, variable,
                            f"{len(admitted)} value-level items admit {_key_text(request.key)}: "
                            + ", ".join(i["OID"] for i in admitted))
            return None
        return self._new_value_level_item(dataset, variable, parent, request)

    def _new_value_level_item(self, dataset: str, variable: str, parent: dict[str, Any],
                              request: Request) -> dict[str, Any]:
        group = self.groups[dataset]
        key = request.key or ()
        item: dict[str, Any] = {"OID": self._unique(".".join(["IT", dataset, variable] +
                                                             [_oid_part(v) for _, v in key]))}
        item["mandatory"] = bool(parent.get("mandatory", False))
        item["name"] = variable
        for field in ("dataType", "length", "significantDigits", "displayFormat", "codeList"):
            if parent.get(field) is not None and not is_placeholder(parent.get(field)):
                item[field] = parent[field]
        dss = provenance.dss_ids(request.concept)
        item["applicableWhen"] = [self._where_clause(dataset, key)]
        for ref in parent.get("implements") or []:
            if ref.get("standard"):
                provenance.add_implements(item, dict(ref))
        if dss and provenance.IN_COSMOS in provenance.input_oids(self.dds):
            provenance.add_implements(item, provenance.ref(
                f"{SDTM_DSS_SYSTEM}/{dss[0]}", input=provenance.IN_COSMOS, relation="specializes",
                label=f"SDTM dataset specialization {dss[0]}"))
        value_list = self.value_lists.get((dataset, variable))
        if value_list is None:
            value_list = {"OID": self._unique(f"VL.{dataset}.{variable}"), "name": f"VL_{dataset}_{variable}",
                          "type": "ValueList", "wasDerivedFrom": parent["OID"], "items": []}
            group.setdefault("slices", []).append(value_list)
            self.value_lists[(dataset, variable)] = value_list
            self.report["createdValueLists"].append(value_list["OID"])
            self.changed.append(value_list)
            # a value-list parent carries no origin (the pagerefs loader drops it too): its
            # value-level items do; the parent's documents move to them
            if parent.get("origin"):
                self._parent_documents[parent["OID"]] = [
                    d for o in parent["origin"] if isinstance(o, dict) for d in o.get("documents") or []]
                self._parent_origin[parent["OID"]] = parent.pop("origin")
                self.report["parentOriginsDropped"].append(parent["OID"])
                self.changed.append(parent)
        value_list.setdefault("items", []).append(item)
        self.dataset_of[item["OID"]] = dataset
        self.report["createdValueLevel"].append(item["OID"])
        self.changed.append(item)
        return item

    def _where_clause(self, dataset: str, key: Key) -> str:
        """A where clause testing exactly ``key`` with EQ: an existing one, or a new one (reusing
        a condition that tests the same thing)."""
        condition_oids = []
        for variable, value in key:
            item_oid = (self.variables.get((dataset, variable)) or {}).get("OID") or f"IT.{dataset}.{variable}"
            found = next((c["OID"] for c in self.dds.get("conditions") or [] if _is_eq(c, item_oid, value)), None)
            if found is None:
                found = self._unique(f"COND.{dataset}.{variable}.{_oid_part(value)}")
                self.dds.setdefault("conditions", []).append({"OID": found, "rangeChecks": [
                    {"comparator": "EQ", "checkValues": [value], "item": item_oid, "softHard": "Soft"}]})
                self.where.conditions[found] = self.dds["conditions"][-1]
                self.changed.append(self.dds["conditions"][-1])
            condition_oids.append(found)
        for wc in self.dds.get("whereClauses") or []:
            if sorted(wc.get("conditions") or []) == sorted(condition_oids):
                return wc["OID"]
        oid = self._unique("WC." + ".".join([dataset] + [f"{v}.{_oid_part(val)}" for v, val in key]))
        clause = {"OID": oid, "conditions": condition_oids}
        self.dds.setdefault("whereClauses", []).append(clause)
        self.where.where_clauses[oid] = condition_oids
        self.report["createdWhereClauses"].append(oid)
        self.changed.append(clause)
        return oid

    def _point_links(self, request: Request, parent: dict[str, Any], item: dict[str, Any]) -> None:
        """Point the field's link (every copy of a field shared by several concepts) at the
        value-level item, unless copies in different concepts need different items."""
        copies = self.fields.get(request.field["OID"]) or [request.field]
        if len(self.field_concepts.get(request.field["OID"]) or ()) > 1:
            return
        for copy in copies:
            target = copy.get("crfSdtmTarget") or {}
            for link in target.get("links") or []:
                if isinstance(link, dict) and link.get("variable") == request.variable \
                        and link.get("item") != item["OID"]:
                    link["item"] = item["OID"]
            if isinstance(target.get("items"), list):
                target["items"] = [item["OID"] if oid == parent["OID"] else oid for oid in target["items"]]

    def _repoint_dangling(self, request: Request, parent: dict[str, Any]) -> None:
        """A field linked at variable level whose link names an item the instance does not hold
        (``IT.VS.VSORRES.SYSBP`` with no value list) is pointed at the variable it sources, so
        ``crfSdtmTarget`` agrees with the lineage (LN-11)."""
        for copy in self.fields.get(request.field["OID"]) or [request.field]:
            target = copy.get("crfSdtmTarget") or {}
            for link in target.get("links") or []:
                old = link.get("item") if isinstance(link, dict) else None
                if not old or old in self.oids or link.get("variable") != request.variable:
                    continue
                link["item"] = parent["OID"]
                if isinstance(target.get("items"), list):
                    items = [parent["OID"] if oid == old else oid for oid in target["items"]]
                    target["items"] = list(OrderedDict.fromkeys(items))
                self.report["linksRepointed"].setdefault(request.field["OID"], {})[old] = parent["OID"]

    # -- origins ------------------------------------------------------------------
    def _add_sources(self, item: dict[str, Any], requests: list[Request],
                     parent: dict[str, Any] | None) -> None:
        sources = list(OrderedDict.fromkeys(r.field["OID"] for r in requests))
        origins = [o for o in item.get("origin") or [] if isinstance(o, dict)]
        real = [o for o in origins if not (is_placeholder(o.get("type")) or is_placeholder(o.get("source")))]
        if not real:
            origin = self._new_origin(item, parent, requests)
            if origins:
                self.report["originsFilled"].append(item["OID"])
            item["origin"] = [origin]
            real = [origin]
            if origin["type"] == "Collected" and not origin.get("documents"):
                self.report["noPages"].append(item["OID"])
        origin = real[0]
        if origin.get("type") == "Protocol":
            origin["type"], origin["source"] = "Assigned", "Sponsor"
            self.report["protocolToAssigned"].append(item["OID"])
        if origin.get("type") not in ("Collected", "Assigned"):
            # a Derived item a field targets (MHENRTPT from the "ongoing" box): linked after the
            # methods' parameters are bound, when they bind no source
            self.derived_targets.setdefault(item["OID"], (item, origin, []))[2].extend(
                s for s in sources if s not in self.derived_targets.get(item["OID"], (None, None, []))[2])
            return
        listed = origin.setdefault("sourceItems", [])
        for oid in sources:
            if not any(isinstance(s, dict) and s.get("item") == oid for s in listed):
                listed.append({"item": oid})
        if origin.get("type") == "Collected" and len(listed) > 1 and parent is None \
                and (self.dataset_of.get(item["OID"]), item.get("name")) not in self.value_lists:
            # several fields, and nothing structured tells them apart (a date and a time
            # concatenated into one --DTC): the validator asks for a value list (LN-10)
            self.report["multipleSources"][item["OID"]] = [s["item"] for s in listed if isinstance(s, dict)]
        self.changed.append(item)

    def _new_origin(self, item: dict[str, Any], parent: dict[str, Any] | None,
                    requests: list[Request]) -> dict[str, Any]:
        """Assigned when the parent is Assigned or Protocol, or every field is Protocol; else
        Collected, from the fields' own source when they agree."""
        parent_origins = (self._parent_origin.get(parent["OID"]) if parent else None) \
            or (parent or {}).get("origin") or []
        parent_type = next((o.get("type") for o in parent_origins if isinstance(o, dict)), None)
        field_origins = [next((o for o in r.field.get("origin") or [] if isinstance(o, dict)), {})
                         for r in requests]
        field_types = {o.get("type") for o in field_origins}
        if parent_type in ("Assigned", "Protocol") or field_types == {"Protocol"}:
            origin: dict[str, Any] = {"type": "Assigned", "source": "Sponsor"}
        else:
            sources = {o.get("source") for o in field_origins if o.get("type") == "Collected"}
            source = sources.pop() if len(sources) == 1 else "Investigator"
            origin = {"type": "Collected", "source": source if source in COLLECTED_SOURCES else "Investigator"}
        documents = self._parent_documents.get(parent["OID"]) if parent else None
        if documents:
            origin["documents"] = json.loads(json.dumps(documents))
        return origin

    # -- Derived variables ----------------------------------------------------------
    def _bind_derived(self) -> None:
        methods = {m.get("OID"): m for m in self.dds.get("methods") or [] if isinstance(m, dict)}
        derived = self.report["derived"]
        for oid, (dataset, variable, item, value_list) in dds_io.define_items(self.dds).items():
            origins = [o for o in item.get("origin") or [] if isinstance(o, dict) and o.get("type") == "Derived"]
            if not origins:
                continue
            if any(o.get("sourceItems") for o in origins):
                derived["kept"].append(oid)
                continue
            method = methods.get(item.get("method"))
            parameters = ((method or {}).get("signature") or {}).get("parameters") or []
            if not parameters:
                derived["unbound"][oid] = {"method": item.get("method"),
                                           "reason": "no method" if method is None else "the method has no parameters"}
                continue
            sources, missing = [], []
            for parameter in parameters:
                name = str(parameter.get("name") or "")
                target = self._resolve(name, dataset, item, value_list is not None)
                if target is None:
                    missing.append(name)
                else:
                    sources.append({"item": target, "parameter": name})
            if missing:
                derived["unbound"][oid] = {"method": item["method"], "unresolved": missing}
                continue
            origins[0]["sourceItems"] = sources
            derived["bound"][oid] = {s["parameter"]: s["item"] for s in sources}
            self.changed.append(item)

    def _link_derived_targets(self) -> None:
        """A Derived item that CRF fields target names them as sources when its method binds no
        source of its own (a placeholder method has no parameters yet): the lineage is true, and
        the validator then reports the method as under-specified (LN-07), not the lineage as
        missing (LN-02, LN-11)."""
        derived = self.report["derived"]
        for oid, (item, origin, fields) in self.derived_targets.items():
            entry = {"origin": origin.get("type"), "fields": fields}
            if origin.get("type") == "Derived" and not origin.get("sourceItems"):
                origin["sourceItems"] = [{"item": f} for f in fields]
                derived["unbound"].pop(oid, None)
                entry["linked"] = True
                self.changed.append(item)
            self.report["derivedTargets"][oid] = entry

    def _resolve(self, name: str, dataset: str, item: dict[str, Any], value_level: bool) -> str | None:
        """The item a method parameter reads, for an item of ``dataset``."""
        group = self.groups.get(dataset) or {}
        domain = str(group.get("domain") or dataset)
        stem = name[2:] if name.startswith("--") else name
        candidates = [name] if not name.startswith("--") else []
        if not stem.startswith(domain):
            candidates.append(domain + stem)
        for candidate in candidates:
            found = self.variables.get((dataset, candidate))
            if found is not None:
                return self._value_level_peer(dataset, candidate, item, value_level) or found["OID"]
        holders = sorted({ds for (ds, var) in self.variables if var == name and ds != dataset})
        if len(holders) == 1:
            return self.variables[(holders[0], name)]["OID"]
        if "DM" in holders:
            return self.variables[("DM", name)]["OID"]
        return None

    def _value_level_peer(self, dataset: str, variable: str, item: dict[str, Any],
                          value_level: bool) -> str | None:
        """For a value-level item, the value-level item of ``variable`` with the same test."""
        if not value_level:
            return None
        key = _eq_key(self.where.of(item), self.discriminators.get(dataset) or set())
        if not key:
            return None
        peers = [i for i in (self.value_lists.get((dataset, variable)) or {}).get("items") or []
                 if _admits(self.where.of(i), key)]
        return peers[0]["OID"] if len(peers) == 1 else None

    # -- helpers ------------------------------------------------------------------
    def _unique(self, oid: str) -> str:
        candidate, n = oid, 2
        while candidate in self.oids:
            candidate, n = f"{oid}.{n}", n + 1
        self.oids.add(candidate)
        return candidate

    def _unmatched(self, field: str, dataset: str, variable: str, reason: str) -> None:
        self.report["unmatched"].setdefault(field, {})[f"{dataset}.{variable}"] = reason

    # -- outputs ------------------------------------------------------------------
    def record_provenance(self) -> None:
        """Record the run (it reads only the instance, using what the CRF specializations and the
        COSMoS dataset specializations it was built from say) and stamp what it changed."""
        declared = provenance.input_oids(self.dds)
        used = [oid for oid in (provenance.IN_CRF_SPEC, provenance.IN_COSMOS) if oid in declared]
        seen: set[int] = set()
        changed = [e for e in self.changed if not (id(e) in seen or seen.add(id(e)))]
        source = provenance.file_input("IN.DDS.LINKER", self.dds_in, "DDS the linker read "
                                       "(the methods loader's output)", "DDS Instance")
        provenance.record_run(self.dds, provenance.GEN_LINKER, "linker", [source], self.started, changed,
                              also_used=used)

    def open_items(self) -> dict[str, int]:
        return {"unmatched": sum(len(v) for v in self.report["unmatched"].values()),
                "noPages": len(self.report["noPages"]),
                "derived unbound": len(self.report["derived"]["unbound"])}

    def save(self) -> None:
        self.record_provenance()
        dds_io.save_dds(self.dds, self.dds_out, self.wrapped)

    def write_report(self, path: str) -> None:
        report = self.report
        derived = report["derived"]
        body = {
            "summary": {
                "fieldsLinked": len({f for fields in report["linked"].values() for f in fields}),
                "itemsGivenSources": len(report["linked"]),
                "valueLevelItemsCreated": len(report["createdValueLevel"]),
                "valueListsCreated": len(report["createdValueLists"]),
                "whereClausesCreated": len(report["createdWhereClauses"]),
                "protocolToAssigned": len(report["protocolToAssigned"]),
                "derivedBound": len(derived["bound"]),
                "derivedUnbound": len(derived["unbound"]),
                "unmatchedFields": len(report["unmatched"]),
            },
            "unmatched": report["unmatched"],
            "derivedUnbound": derived["unbound"],
            "noPages": report["noPages"],
            "multipleSources": report["multipleSources"],
            "linksRepointed": report["linksRepointed"],
            "protocolToAssigned": report["protocolToAssigned"],
            "parentOriginsDropped": report["parentOriginsDropped"],
            "derivedTargets": report["derivedTargets"],
            "createdValueLevel": report["createdValueLevel"],
            "createdValueLists": report["createdValueLists"],
            "createdWhereClauses": report["createdWhereClauses"],
            "linked": report["linked"],
            "derivedBound": derived["bound"],
            "derivedKept": derived["kept"],
        }
        header = ("# Linker report (pipeline stage L): the backward lineage written into the DDS.\n"
                  "# unmatched: CRF fields whose target has no Define item (or no single value-level item);\n"
                  "# derivedUnbound: Derived items whose method parameters do not all resolve to items;\n"
                  "# noPages: new Collected items without aCRF pages (the Define generator writes a page placeholder).\n")
        Path(path).write_text(header + yaml.safe_dump(body, sort_keys=False, allow_unicode=True, width=110),
                              encoding="utf-8")

    def summary(self) -> str:
        r, d = self.report, self.report["derived"]
        lines = ["", "Linker summary", "--------------",
                 f"  items given CRF sources ... {len(r['linked'])}",
                 f"  value-level items created  {len(r['createdValueLevel'])} "
                 f"({len(r['createdValueLists'])} new value lists, {len(r['createdWhereClauses'])} where clauses)",
                 f"  Protocol -> Assigned ..... {len(r['protocolToAssigned'])}",
                 f"  Derived items bound ...... {len(d['bound'])} (kept {len(d['kept'])})"]
        lines += [f"  open {name:.<21} {count}" for name, count in self.open_items().items()]
        return "\n".join(lines)


def _fixed_values(concept: dict[str, Any]) -> dict[str, str]:
    """The values a concept's CRF specialization fixes: its ``SDTM`` aliases (``DSCAT = PROTOCOL
    MILESTONE; DSDECOD = INFORMED CONSENT OBTAINED``) and its pre-specified Protocol fields that
    target one variable."""
    fixed: dict[str, str] = {}
    for alias in concept.get("aliases") or []:
        if alias.get("context") != "SDTM":
            continue
        for part in str(alias.get("name") or "").split(";"):
            match = _ALIAS.match(part)
            if match:
                fixed.setdefault(match.group(1), match.group(2))
    for field in concept.get("items") or []:
        links = [link for link in (field.get("crfSdtmTarget") or {}).get("links") or [] if isinstance(link, dict)]
        types = {o.get("type") for o in field.get("origin") or [] if isinstance(o, dict)}
        if field.get("preSpecifiedValue") not in (None, "") and len(links) == 1 and types == {"Protocol"} \
                and links[0].get("variable"):
            fixed.setdefault(str(links[0]["variable"]), str(field["preSpecifiedValue"]))
    return fixed


def _eq_key(where: Where, discriminators: set[str]) -> Key | None:
    pairs = [(v, values[0]) for v, (comparator, values) in where.items()
             if comparator == "EQ" and v in discriminators and values]
    return tuple(sorted(pairs)) or None


def _admits(where: Where, key: Key | None) -> bool:
    if not key:
        return False
    for variable, value in key:
        tested = where.get(variable)
        if tested is None or not admits(tested[0], tested[1], value):
            return False
    return True


def _is_eq(condition: dict[str, Any], item_oid: str, value: str) -> bool:
    checks = condition.get("rangeChecks") or []
    return (len(checks) == 1 and not condition.get("conditions")
            and str(checks[0].get("comparator") or "").upper() == "EQ"
            and checks[0].get("item") == item_oid and [str(v) for v in checks[0].get("checkValues") or []] == [value])


def _oid_part(value: str) -> str:
    return _OID_PART.sub("-", str(value)).strip("-").upper() or "X"


def _key_text(key: Key | None) -> str:
    return " and ".join(f"{v} = {val}" for v, val in key or ())


def set_cmd_line_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m loaders.linker",
        description="Write the backward lineage (origin.sourceItems) into a combined DDS (stage L).")
    parser.add_argument("--dds_in", required=True, help="the DDS the methods loader wrote")
    parser.add_argument("--dds_out", required=True, help="the DDS to write, with the lineage")
    parser.add_argument("--report", help="the linker-report.yaml to write")
    parser.add_argument("-l", "--log-level", default="INFO", choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    return parser.parse_args()


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = set_cmd_line_args()
    logging.basicConfig(level=getattr(logging, args.log_level), format="%(levelname)s - %(name)s - %(message)s")
    try:
        linker = Linker(args.dds_in, args.dds_out)
        linker.process()
    except LinkerError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
    linker.save()
    print(f"✅ DDS with backward lineage written to {args.dds_out}")
    if args.report:
        linker.write_report(args.report)
        print(f"✅ linker report written to {args.report}")
    print(linker.summary())


if __name__ == "__main__":
    main()
