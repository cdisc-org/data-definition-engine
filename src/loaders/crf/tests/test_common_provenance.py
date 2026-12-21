"""Tests for the shared DDS helpers the loaders use for traceability: ``loaders.common.dds_io``
(normalizing a DDS written before, saving without nulls) and ``loaders.common.provenance``
(inputs, generation activities, references)."""
from __future__ import annotations

import json

import pytest

from loaders.common import provenance as P
from loaders.common.dds_io import (ACRF_OID, annotated_crf, assign_document_oids, normalize_dds,
                                   save_dds)


def _old_shapes() -> dict:
    """A DDS in the shapes the loaders wrote before the traceability work."""
    return {
        "annotatedCRF": [{"leafID": "LF.acrf", "href": "acrf.pdf"}],
        "concepts": [{"OID": "CONC.1", "properties": ["CONCPROP.1"]}],
        "conceptProperties": [{"OID": "CONCPROP.1", "name": "VSORRES"}],
        "codeLists": [{"OID": "CL.1", "codeListItems": [
            {"codedValue": "Y", "coding": [{"code": "C49488", "codeSystem": "http://www.cdisc.org"}]}]}],
        "itemGroups": [{
            "OID": "IG.SV", "name": "SV", "standardOID": "STD.SDTMIG",
            "observationClass": {"name": "SPECIAL-PURPOSE"},
            "items": [{"OID": "IT.SV.VISITNUM", "length": None,
                       "origin": {"type": "Protocol", "source": "Sponsor"}}],
        }],
    }


class TestNormalize:
    def test_the_old_shapes_become_the_models(self):
        dds = _old_shapes()
        changes = normalize_dds(dds)
        group = dds["itemGroups"][0]
        item = group["items"][0]
        assert item["origin"] == [{"type": "Protocol", "source": "Sponsor"}]        # 1: a list
        assert "length" not in item                                                 # 2: no null
        assert "annotatedCRF" not in dds                                            # 3, 4
        assert dds["annotatedCRFs"] == {"OID": ACRF_OID, "leafID": "LF.acrf", "href": "acrf.pdf"}
        assert dds["codeLists"][0]["codeListItems"][0]["coding"]["code"] == "C49488"  # 5: one object
        assert "conceptProperties" not in dds                                       # 6: inlined
        assert dds["concepts"][0]["properties"] == [{"OID": "CONCPROP.1", "name": "VSORRES"}]
        assert group["standard"] == "STD.SDTMIG" and "standardOID" not in group     # 7
        assert group["observationClass"]["name"] == "SPECIAL PURPOSE"               # 8
        assert len(changes) >= 8

    def test_normalizing_twice_changes_nothing_more(self):
        dds = _old_shapes()
        normalize_dds(dds)
        once = json.dumps(dds, sort_keys=True)
        assert [c for c in normalize_dds(dds) if "studyName" not in c] == []
        assert json.dumps(dds, sort_keys=True) == once

    def test_the_annotated_crf_is_read_in_either_shape(self):
        assert annotated_crf({"annotatedCRFs": [{"leafID": "A"}]}) == {"leafID": "A"}
        assert annotated_crf({"annotatedCRFs": {"leafID": "B"}}) == {"leafID": "B"}
        assert annotated_crf({}) is None


class TestSave:
    def test_nulls_are_left_out_and_document_references_get_oids(self, tmp_path):
        dds = {"itemGroups": [{"OID": "IG.VS", "items": [{
            "OID": "IT.VS.VSORRES", "length": None,
            "origin": [{"type": "Collected", "documents": [{"leafID": "LF.acrf", "pages": [3]},
                                                           {"leafID": "LF.acrf", "pages": [9]}]}]}]}],
            "methods": [{"OID": "MT.SEQ", "documents": [{"leafID": "LF.alg"}]}]}
        out = tmp_path / "dds.json"
        save_dds(dds, out)
        saved = json.loads(out.read_text())
        item = saved["itemGroups"][0]["items"][0]
        assert "length" not in item
        assert [d["OID"] for d in item["origin"][0]["documents"]] == ["DR.IT.VS.VSORRES.1",
                                                                     "DR.IT.VS.VSORRES.2"]
        assert saved["methods"][0]["documents"][0]["OID"] == "DR.MT.SEQ"
        assert "OID" not in dds["methods"][0]["documents"][0]        # the caller's dict is untouched

    def test_document_oids_never_collide_with_an_existing_oid(self):
        dds = {"itemGroups": [{"items": [{"OID": "IT.A", "origin": [{"documents": [{"leafID": "L"}]}]}]}],
               "methods": [{"OID": "DR.IT.A"}]}
        assign_document_oids(dds)
        assert dds["itemGroups"][0]["items"][0]["origin"][0]["documents"][0]["OID"] == "DR.IT.A.2"


class TestProvenance:
    def test_an_input_type_outside_the_model_is_refused(self, tmp_path):
        source = tmp_path / "x.json"
        source.write_text("{}")
        assert P.file_input("IN.X", source, "x", "DDS Instance")["checksum"].startswith("sha256:")
        with pytest.raises(ValueError, match="InputType"):
            P.file_input("IN.X", source, "x", "DDS")

    def test_activities_chain_and_use_only_declared_inputs(self):
        doc: dict = {}
        P.add_input(doc, {"OID": "IN.A", "name": "a", "type": "Other", "version": "1"})
        first = P.add_activity(doc, P.activity("GEN.1", "first", ["IN.A", "IN.UNDECLARED"], "t0",
                                               revision="abc"))
        second = P.add_activity(doc, P.activity("GEN.2", "second", ["IN.A"], "t1", revision="abc"))
        assert first["used"] == ["IN.A"] and "informedBy" not in first
        assert second["informedBy"] == ["GEN.1"]
        assert first["toolVersion"] == "unreleased" and first["toolRevision"] == "abc"
        P.add_activity(doc, P.activity("GEN.1", "first again", ["IN.A"], "t2", revision="abc"))
        assert [a["OID"] for a in doc["generation"]] == ["GEN.1", "GEN.2"]   # a re-run replaces

    def test_the_sdtm_claim_replaces_the_legacy_define_claim(self):
        doc = {"profile": [P.LEGACY_DEFINE_CLAIM, P.CRF_CLAIM]}
        P.set_claims(doc, P.SDTM_CLAIM)
        assert doc["profile"] == [P.CRF_CLAIM, P.SDTM_CLAIM]

    def test_a_reference_names_exactly_one_standard_or_input(self):
        assert P.ref("u", input="IN.USDM") == {"uri": "u", "input": "IN.USDM"}
        for bad in ({}, {"input": "IN.USDM", "standard": "STD.SDTMIG"}):
            with pytest.raises(ValueError):
                P.ref("u", **bad)

    def test_dataset_specializations_are_read_from_implements_or_coding(self):
        element = {"coding": [{"code": "SYSBP", "codeSystem": P.DSS_SYSTEM}],
                   "implements": [{"uri": f"{P.DSS_SYSTEM}/DIABP", "input": "IN.COSMOS"},
                                  {"uri": f"{P.DSS_SYSTEM}/SYSBP", "input": "IN.COSMOS"}]}
        assert P.dss_ids(element) == ["SYSBP", "DIABP"]
