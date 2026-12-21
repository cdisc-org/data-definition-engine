"""A small combined DDS for the linker tests: a VS and a DM dataset on the Define side, and a form
whose concepts collect VS for two tests (systolic and diastolic blood pressure) and DM dates.

Each concept names its test in a different structured way, so all three of the linker's rules are
exercised: SYSBP by its ``SDTM`` alias (``VSTESTCD = SYSBP``), DIABP by its biomedical concept code
in the VSTESTCD code list, and neither by annotation text (which the linker never reads).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SRC_DIR = Path(__file__).resolve().parents[3]
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

LIB = "https://library.cdisc.org/api"
BC_SYSTEM = f"{LIB}/mdr/bc/biomedicalconcepts"
DSS_SYSTEM = f"{LIB}/mdr/specializations/sdtm/datasetspecializations"
COLLECTED = {"type": "Collected", "source": "Investigator"}
PROTOCOL = {"type": "Protocol", "source": "Sponsor"}


def _item(oid: str, origin: dict | None = None, method: str | None = None, **extra) -> dict:
    item = {"OID": oid, "name": oid.rsplit(".", 1)[-1], "dataType": "text", "length": 8, **extra}
    if origin:
        item["origin"] = [dict(origin)]
    if method:
        item["method"] = method
    return item


def _field(oid: str, annotation: str, links: list[dict], origin: dict = COLLECTED,
           variables: list[str] | None = None, **extra) -> dict:
    target = {"annotation": annotation, "links": links,
              "variables": variables or [link["variable"] for link in links]}
    items = [link["item"] for link in links if link.get("item")]
    if items:
        target["items"] = items
    return {"OID": oid, "name": oid.rsplit(".", 1)[-1], "dataType": "text",
            "origin": [dict(origin)], "crfSdtmTarget": target, **extra}


def small_dds() -> dict:
    derived = {"type": "Derived", "source": "Sponsor"}
    vs = {"OID": "IG.VS", "name": "VS", "domain": "VS", "purpose": "Tabulation", "items": [
        _item("IT.VS.USUBJID", {"type": "Assigned", "source": "Sponsor"}),
        _item("IT.VS.VSSEQ", derived, "MT.SEQ", dataType="integer"),
        _item("IT.VS.VSTESTCD", {"type": "Assigned", "source": "Sponsor"}, codeList="CL.VSTESTCD"),
        _item("IT.VS.VSCAT", PROTOCOL),
        _item("IT.VS.VSPOS", {**COLLECTED, "documents": [{"leafID": "LF.acrf", "pages": [3]}]}),
        _item("IT.VS.VSORRES", COLLECTED),
        _item("IT.VS.VSORRESU", PROTOCOL),
        _item("IT.VS.VSSTRESN", derived, "MT.VS.VSSTRESN", dataType="float", significantDigits=1),
        _item("IT.VS.VSBLFL", derived, "MT.VS.VSBLFL"),
        _item("IT.VS.VSLOBXFL", derived, "MT.VS.VSLOBXFL"),
        _item("IT.VS.VSDTC", COLLECTED, dataType="datetime"),
        _item("IT.VS.VSDY", derived, "MT.VS.VSDY", dataType="integer"),
    ]}
    dm = {"OID": "IG.DM", "name": "DM", "domain": "DM", "purpose": "Tabulation", "items": [
        _item("IT.DM.USUBJID", {"type": "Assigned", "source": "Sponsor"}),
        _item("IT.DM.RFSTDTC", COLLECTED, dataType="datetime"),
        _item("IT.DM.BRTHDTC", COLLECTED, dataType="datetime"),
    ]}
    vsdat = _field("IT.CRF.VSDAT", "VSDTC", [{"dataset": "VS", "variable": "VSDTC", "item": "IT.VS.VSDTC"}])
    sysbp = {"OID": "IG.CON.SYSBP", "type": "Concept", "domain": "VS",
             "aliases": [{"context": "SDTM", "name": "VSTESTCD = SYSBP; VSTEST = Systolic Blood Pressure"}],
             "coding": [{"code": "C25298", "codeSystem": BC_SYSTEM}, {"code": "SYSBP", "codeSystem": DSS_SYSTEM}],
             "items": [
                 vsdat,
                 _field("IT.CRF.SYSBP_VSPOS", "VSPOS when VSTESTCD = SYSBP",
                        [{"dataset": "VS", "variable": "VSPOS", "item": "IT.VS.VSPOS"}]),
                 # its link names a value-level item no one wrote yet; VSTESTCD is the condition only
                 _field("IT.CRF.SYSBP_VSORRES", "VSORRES when VSTESTCD = SYSBP",
                        [{"dataset": "VS", "variable": "VSORRES", "item": "IT.VS.VSORRES.SYSBP"}],
                        variables=["VSORRES", "VSTESTCD"]),
                 _field("IT.CRF.SYSBP_VSORRESU", "VSORRESU = mmHg when VSTESTCD = SYSBP",
                        [{"dataset": "VS", "variable": "VSORRESU"}], origin=PROTOCOL, preSpecifiedValue="mmHg"),
                 _field("IT.CRF.VSCAT", "VSCAT = VITAL SIGNS", [{"dataset": "VS", "variable": "VSCAT"}],
                        origin=PROTOCOL, preSpecifiedValue="VITAL SIGNS"),
                 _field("IT.CRF.SYSBP_VSBLFL", "VSBLFL", [{"dataset": "VS", "variable": "VSBLFL"}]),
                 _field("IT.CRF.SYSBP_VSNAM", "VSNAM", [{"dataset": "VS", "variable": "VSNAM"}]),
             ]}
    diabp = {"OID": "IG.CON.DIABP", "type": "Concept", "domain": "VS",
             "coding": [{"code": "C25299", "codeSystem": BC_SYSTEM}],
             "items": [
                 vsdat,           # the same dict: one field shared by both concepts
                 _field("IT.CRF.DIABP_VSPOS", "VSPOS when VSTESTCD = DIABP",
                        [{"dataset": "VS", "variable": "VSPOS", "item": "IT.VS.VSPOS"}]),
                 _field("IT.CRF.DIABP_VSORRES", "VSORRES when VSTESTCD = DIABP",
                        [{"dataset": "VS", "variable": "VSORRES", "item": "IT.VS.VSORRES"}]),
                 _field("IT.CRF.DIABP_VSORRESU", "VSORRESU = mmHg when VSTESTCD = DIABP",
                        [{"dataset": "VS", "variable": "VSORRESU"}], origin=PROTOCOL, preSpecifiedValue="mmHg"),
             ]}
    dm_concept = {"OID": "IG.CON.DM", "type": "Concept", "domain": "DM", "items": [
        _field("IT.CRF.BRTHDAT", "BRTHDTC", [{"dataset": "DM", "variable": "BRTHDTC", "item": "IT.DM.BRTHDTC.X"}]),
        _field("IT.CRF.BRTHTIM", "BRTHDTC", [{"dataset": "DM", "variable": "BRTHDTC", "item": "IT.DM.BRTHDTC"}]),
    ]}
    lb = {"OID": "IG.CON.LB", "type": "Concept", "domain": "LB", "items": [
        _field("IT.CRF.LBNAM", "LBNAM", [{"dataset": "LB", "variable": "LBNAM"}]),
    ]}
    form = {"OID": "IG.FORM.VS", "type": "Form", "name": "Vital Signs", "slices": [
        {"OID": "IG.SEC.VS", "type": "Section", "slices": [sysbp, diabp, dm_concept, lb]}]}

    def method(oid: str, *parameters: str) -> dict:
        signature = {"parameters": [{"OID": f"PA.{oid}.{n}", "name": n} for n in parameters]}
        return {"OID": oid, "name": oid, "type": "Computation", "signature": signature}

    return {
        "OID": "MDV.TEST", "studyName": "TEST", "profile": ["https://cdisc.org/dds/profiles/crf/1.0"],
        "inputs": [{"OID": "IN.COSMOS", "name": "COSMoS", "type": "COSMoS", "version": "v2"}],
        "generation": [{"OID": "GEN.DDE.METHODS", "tool": "methods loader", "toolVersion": "unreleased"}],
        "itemGroups": [vs, dm, form],
        "codeLists": [{"OID": "CL.VSTESTCD", "name": "VSTESTCD", "dataType": "text", "codeListItems": [
            {"codedValue": "SYSBP", "coding": {"code": "C25298", "codeSystem": BC_SYSTEM}},
            {"codedValue": "DIABP", "coding": {"code": "C25299", "codeSystem": BC_SYSTEM}}]}],
        "methods": [method("MT.SEQ", "USUBJID", "--TESTCD"), method("MT.VS.VSSTRESN", "VSORRES"),
                    method("MT.VS.VSDY", "VSDTC", "RFSTDTC"),
                    method("MT.VS.VSBLFL"), method("MT.VS.VSLOBXFL")],       # placeholders: no parameters
    }


@pytest.fixture
def dds_file(tmp_path) -> Path:
    path = tmp_path / "dds-methods.json"
    path.write_text(json.dumps(small_dds()))
    return path
