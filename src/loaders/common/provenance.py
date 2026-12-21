"""Metadata provenance for the DDS instances the DDE writes (DDS traceability, plan section 6).

Every DDE loader records, as it loads, what the instance was generated from and by what:

* root claims and identity: ``profile`` (one conformance claim per lifecycle stage the instance
  holds), ``version`` and ``href``;
* ``inputs``: every source the loader read, each with a version (rule MP-02), a ``checksum``
  (``sha256:`` over the bytes) for file inputs and ``retrieved`` for API inputs;
* ``generation``: one activity per loader run, naming the tool, its version and revision and the
  inputs it ``used`` (MP-04), chained to the activity before it with ``informedBy``;
* ``implements`` on elements: the external specification element each one instantiates (an SDTMIG
  variable, a CDASHIG field, a USDM element...), naming the declared standard or input it belongs
  to (MP-01);
* ``generatedBy`` on elements: the activities that created or changed them (MP-05).

The DDE has no release numbers yet, so ``toolVersion`` is ``unreleased`` and ``toolRevision``
is the git commit (with ``-dirty`` when tracked files have uncommitted changes).

Everything here is the standard library only, so the Define loader (which runs from its own
directory with flat imports) can use it too.
"""
from __future__ import annotations

import copy
import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator

REPO_ROOT = Path(__file__).resolve().parents[3]
LIBRARY_BASE = "https://library.cdisc.org/api"

CRF_CLAIM = "https://cdisc.org/dds/profiles/crf/1.0"
SDTM_CLAIM = "https://cdisc.org/dds/profiles/define-xml/sdtm/1.0"
#: the parent Define-XML profile claim the loaders wrote before the SDTM profile existed
LEGACY_DEFINE_CLAIM = "https://cdisc.org/dds/profiles/define-xml/1.0"

TOOL = "CDISC 360i data-definition-engine"
TOOL_VERSION = "unreleased"
DEFAULT_INSTANCE_VERSION = "0.1.0"

# Input OIDs shared by the loaders, so two loaders that read the same source declare it once.
IN_USDM = "IN.USDM"
IN_SDTMIG = "IN.LIB.SDTMIG"
IN_SDTMCT = "IN.CT.SDTM"
IN_COSMOS = "IN.COSMOS"
IN_CDASHIG = "IN.LIB.CDASHIG"
IN_CDASHCT = "IN.CT.CDASH"
IN_CRF_SPEC = "IN.LIB.CRF"

# Generation activity OIDs, one per DDE stage.
GEN_DEFINE = "GEN.DDE.DEFINE"
GEN_CRF = "GEN.DDE.CRF"
GEN_PAGEREFS = "GEN.DDE.PAGEREFS"
GEN_DEFAULTS = "GEN.DDE.DEFAULTS"
GEN_METHODS = "GEN.DDE.METHODS"
GEN_LINKER = "GEN.DDE.LINKER"


# -- small values ---------------------------------------------------------------------------

def now() -> str:
    """The current time in UTC, to the second, as an ISO 8601 date-time with an offset."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def iso_utc(timestamp: float) -> str:
    """A POSIX timestamp as :func:`now` formats it."""
    return datetime.fromtimestamp(timestamp, timezone.utc).replace(microsecond=0).isoformat()


def sha256_file(path: str | Path) -> str:
    """``sha256:`` and the hex digest of a file's bytes (``Input.checksum``)."""
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return f"sha256:{digest.hexdigest()}"


def content_version(path: str | Path) -> str:
    """A version for a file that carries none of its own (a review file, a sponsor dictionary):
    the start of its sha256, so the version changes exactly when the content does."""
    return sha256_file(path)[:19]          # "sha256:" + 12 hex digits


def git_revision(path: str | Path = REPO_ROOT) -> str | None:
    """The short commit of the git checkout holding ``path``, with ``-dirty`` when tracked files
    have uncommitted changes; ``None`` outside a checkout or without git."""
    try:
        rev = subprocess.run(["git", "rev-parse", "--short=7", "HEAD"], cwd=path, capture_output=True,
                             text=True, timeout=10, check=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=path,
                               capture_output=True, text=True, timeout=10, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return f"{rev}-dirty" if rev and dirty else (rev or None)


def file_href(path: str | Path) -> str:
    """Where a file input came from: its path relative to the repository root when it is inside
    the DDE checkout (stable across machines), else its absolute ``file:`` URI."""
    resolved = Path(path).resolve()
    try:
        return resolved.relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return resolved.as_uri()


def strip_nulls(node: Any) -> Any:
    """A deep copy without ``None`` values: a key whose value is ``null`` is left out (W0), and
    so is a ``null`` list element."""
    if isinstance(node, dict):
        return {k: strip_nulls(v) for k, v in node.items() if v is not None}
    if isinstance(node, list):
        return [strip_nulls(v) for v in node if v is not None]
    return copy.deepcopy(node)


# -- the instance root ----------------------------------------------------------------------

def set_claims(doc: dict[str, Any], *claims: str) -> None:
    """Add root conformance claims, keeping those already there. The parent Define-XML claim the
    loaders wrote before the SDTM profile existed is replaced by the SDTM claim."""
    current = [c for c in doc.get("profile") or [] if isinstance(c, str)]
    if SDTM_CLAIM in claims or any(c == SDTM_CLAIM for c in current):
        current = [c for c in current if c != LEGACY_DEFINE_CLAIM]
    for claim in claims:
        if claim not in current:
            current.append(claim)
    doc["profile"] = current


def set_identity(doc: dict[str, Any], version: str | None = None, href: str | None = None) -> None:
    """Set the instance's ``version`` and ``href``. An explicit value wins; otherwise a value the
    instance already has is kept, and a new instance gets the default version."""
    if version:
        doc["version"] = version
    else:
        doc.setdefault("version", DEFAULT_INSTANCE_VERSION)
    if href:
        doc["href"] = href


# -- inputs and activities ------------------------------------------------------------------

def add_input(doc: dict[str, Any], entry: dict[str, Any]) -> dict[str, Any]:
    """Declare an input. An input with the same OID is replaced in place, so a later loader that
    read the same source records what it actually read."""
    entry = {k: v for k, v in entry.items() if v not in (None, "")}
    inputs = doc.setdefault("inputs", [])
    for i, existing in enumerate(inputs):
        if isinstance(existing, dict) and existing.get("OID") == entry["OID"]:
            inputs[i] = entry
            return entry
    inputs.append(entry)
    return entry


def input_oids(doc: dict[str, Any]) -> set[str]:
    return {i["OID"] for i in doc.get("inputs") or [] if isinstance(i, dict) and i.get("OID")}


#: ``Input.type`` values the DDS model allows (InputType)
INPUT_TYPES = ("USDM", "CDISC Library", "COSMoS", "Controlled Terminology", "CRF Specialization",
               "Sponsor Metadata", "Data Transfer Agreement", "DDS Instance", "Other")


def _check_input_type(type_: str) -> None:
    if type_ not in INPUT_TYPES:
        raise ValueError(f"input type {type_!r} is not a DDS InputType ({', '.join(INPUT_TYPES)})")


def file_input(oid: str, path: str | Path, name: str, type_: str, version: str | None = None,
               standard: str | None = None) -> dict[str, Any]:
    """An input read from a file: its href, its checksum, and its version (or the start of its
    checksum when the file carries no version of its own)."""
    _check_input_type(type_)
    return {"OID": oid, "name": name, "type": type_, "version": version or content_version(path),
            "href": file_href(path), "checksum": sha256_file(path), "standard": standard}


def usdm_input(path: str | Path, usdm: dict[str, Any], study_name: str | None = None) -> dict[str, Any]:
    """The USDM study definition: its ``usdmVersion`` and checksum. The producing tool (the
    ``systemName`` and ``systemVersion`` SoA Workbench and E2J write) goes into the name."""
    system = " ".join(str(usdm.get(k)) for k in ("systemName", "systemVersion") if usdm.get(k))
    name = f"{study_name or 'Study'} USDM study definition" + (f" ({system})" if system else "")
    return file_input(IN_USDM, path, name, "USDM", str(usdm.get("usdmVersion") or "unknown"))


def library_input(oid: str, name: str, version: str, path: str, retrieved: str | None,
                  standard: str | None = None, type_: str = "CDISC Library") -> dict[str, Any]:
    """An input read from the CDISC Library API: its base path and when it was retrieved."""
    _check_input_type(type_)
    return {"OID": oid, "name": name, "type": type_, "version": version,
            "href": f"{LIBRARY_BASE}{path}", "retrieved": retrieved, "standard": standard}


def activity(oid: str, stage: str, used: Iterable[str], started: str, target_profile: str | None = None,
             revision: str | None = None) -> dict[str, Any]:
    """A generation activity for one DDE loader run."""
    entry = {"OID": oid, "tool": f"{TOOL} {stage}", "toolVersion": TOOL_VERSION,
             "toolRevision": revision if revision is not None else git_revision(),
             "startedAt": started, "endedAt": now(), "used": list(dict.fromkeys(used)),
             "targetProfile": target_profile}
    return {k: v for k, v in entry.items() if v not in (None, "", [])}


def add_activity(doc: dict[str, Any], entry: dict[str, Any]) -> dict[str, Any]:
    """Record a generation activity, informed by the activity before it (the chain of incremental
    loads). Its ``used`` keeps only declared inputs. An activity with the same OID is a re-run
    of that loader on this instance and replaces it."""
    generation = doc.setdefault("generation", [])
    declared = input_oids(doc)
    entry = dict(entry)
    entry["used"] = [u for u in entry.get("used") or [] if u in declared]
    previous = [a for a in generation if isinstance(a, dict) and a.get("OID") != entry["OID"]]
    if previous and "informedBy" not in entry:
        entry["informedBy"] = [previous[-1]["OID"]]
    for i, existing in enumerate(generation):
        if isinstance(existing, dict) and existing.get("OID") == entry["OID"]:
            generation[i] = entry
            return entry
    generation.append(entry)
    return entry


def record_run(doc: dict[str, Any], oid: str, stage: str, inputs: Iterable[dict[str, Any] | None],
               started: str, elements: Iterable[dict[str, Any]] = (),
               also_used: Iterable[str] = ()) -> dict[str, Any]:
    """Record one enrichment loader run: declare the files it read, add its activity (informed
    by the activity before it) and stamp the elements it changed with ``generatedBy``.

    :param inputs: the run's own inputs (``None`` entries are skipped)
    :param also_used: inputs declared before that the run also used
    """
    used = []
    for entry in inputs:
        if entry:
            used.append(add_input(doc, entry)["OID"])
    used.extend(also_used)
    run = add_activity(doc, activity(oid, stage, used, started))
    for element in elements:
        stamp(element, oid)
    return run


def library_file_inputs(prefix: str, paths: Iterable[str | Path], type_: str) -> list[dict[str, Any]]:
    """One input per sponsor-editable library file (defaults dictionary, method library), named
    by the file's own ``name``; its version is the start of its checksum, since the files carry
    none of their own. OIDs are ``<prefix>.1``, ``<prefix>.2`` in the order given."""
    entries = []
    for i, path in enumerate(paths, start=1):
        try:
            name = json.loads(Path(path).read_text(encoding="utf-8")).get("name")
        except (OSError, ValueError, AttributeError):
            name = None
        entries.append(file_input(f"{prefix}.{i}", path, name or Path(path).name, type_))
    return entries


def elements_by_oid(doc: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Every item group (slices included) and item with an OID, the first of each OID."""
    found: dict[str, dict[str, Any]] = {}
    groups = doc.get("itemGroups") or []
    for element in list(walk_groups(groups)) + [item for _, item in walk_items(groups)]:
        if isinstance(element.get("OID"), str):
            found.setdefault(element["OID"], element)
    return found


def patch_input(oid: str, path: str | Path | None, name: str) -> dict[str, Any] | None:
    """A review file a person answered (define patch, origin review), when it exists."""
    if not path or not Path(path).is_file():
        return None
    return file_input(oid, path, name, "Sponsor Metadata")


# -- elements -------------------------------------------------------------------------------

#: the code system (and URI base) of COSMoS SDTM dataset specializations
DSS_SYSTEM = f"{LIBRARY_BASE}/mdr/specializations/sdtm/datasetspecializations"


def dss_ids(element: dict[str, Any]) -> list[str]:
    """The SDTM dataset specializations an element names: in ``implements`` (how the Define-XML
    SDTM profile, which allows no ``coding`` on items, records them) or in ``coding`` (how they
    were recorded before, and still are on CRF Concept groups)."""
    ids = [c.get("code") for c in element.get("coding") or []
           if isinstance(c, dict) and c.get("codeSystem") == DSS_SYSTEM and c.get("code")]
    ids += [str(r["uri"]).rsplit("/", 1)[-1] for r in element.get("implements") or []
            if isinstance(r, dict) and str(r.get("uri") or "").startswith(DSS_SYSTEM + "/")]
    return list(dict.fromkeys(ids))


def stamp(element: dict[str, Any], activity_oid: str) -> None:
    """Attribute an element to a generation activity (``generatedBy``)."""
    stamps = element.setdefault("generatedBy", [])
    if activity_oid not in stamps:
        stamps.append(activity_oid)


def ref(uri: str, *, standard: str | None = None, input: str | None = None,  # noqa: A002
        label: str | None = None, relation: str | None = None) -> dict[str, Any]:
    """An ``ExternalReference``: exactly one of ``standard`` or ``input`` (MP-01)."""
    if bool(standard) == bool(input):
        raise ValueError("an external reference names exactly one standard or input")
    entry = {"uri": uri, "standard": standard, "input": input, "relation": relation, "label": label}
    return {k: v for k, v in entry.items() if v}


def add_implements(element: dict[str, Any], reference: dict[str, Any]) -> None:
    """Add an external reference to an element, once per URI."""
    refs = element.setdefault("implements", [])
    if not any(isinstance(r, dict) and r.get("uri") == reference["uri"] for r in refs):
        refs.append(reference)


def walk_items(groups: Iterable[dict[str, Any]]) -> Iterator[tuple[dict[str, Any], dict[str, Any]]]:
    """(group, item) for every item of every group and slice, groups before their slices."""
    for group in groups:
        for item in group.get("items") or []:
            yield group, item
        yield from walk_items(group.get("slices") or [])


def walk_groups(groups: Iterable[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    """Every group and slice, depth first."""
    for group in groups:
        yield group
        yield from walk_groups(group.get("slices") or [])


# -- API retrieval times --------------------------------------------------------------------

class Retrievals:
    """When each CDISC Library path was obtained, so an API input can record ``retrieved``.

    A response read from the on-disk cache was retrieved when the cache entry was written; one
    fetched now was retrieved now. The input's ``retrieved`` is the earliest time among the
    paths under its base path: the oldest data the loader used.
    """

    def __init__(self) -> None:
        self.times: dict[str, float] = {}

    def record(self, path: str, timestamp: float) -> None:
        if path not in self.times or timestamp < self.times[path]:
            self.times[path] = timestamp

    def earliest(self, *prefixes: str) -> str | None:
        stamps = [t for p, t in self.times.items() if any(p.lstrip("/").startswith(x.lstrip("/"))
                                                           for x in prefixes)]
        return iso_utc(min(stamps)) if stamps else None
