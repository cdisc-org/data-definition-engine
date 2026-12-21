"""Tests for the linker (pipeline stage L): backward lineage written into a combined DDS."""
from __future__ import annotations

import json
import subprocess
import sys

import pytest
import yaml

from loaders.common import provenance
from loaders.linker.linker import Linker, LinkerError

from .conftest import SRC_DIR


@pytest.fixture
def linked(dds_file, tmp_path):
    """The linker run on the small DDS: (linker, the DDS it saved, its report)."""
    linker = Linker(str(dds_file), str(tmp_path / "dds-linked.json"))
    linker.process()
    linker.save()
    linker.write_report(str(tmp_path / "linker-report.yaml"))
    saved = json.loads((tmp_path / "dds-linked.json").read_text())
    report = yaml.safe_load((tmp_path / "linker-report.yaml").read_text())
    return linker, saved, report


def _groups(dds):
    return {g["OID"]: g for g in dds["itemGroups"]}


def _items(dds):
    found = {}
    for group in provenance.walk_groups(dds["itemGroups"]):
        for item in group.get("items") or []:
            found.setdefault(item["OID"], item)
    return found


def _sources(item):
    return [s["item"] for o in item.get("origin") or [] for s in o.get("sourceItems") or []]


def _field(dds, oid, concept="IG.CON.SYSBP"):
    concepts = {g["OID"]: g for g in provenance.walk_groups(dds["itemGroups"])}
    return next(i for i in concepts[concept]["items"] if i["OID"] == oid)


class TestValueLevel:
    def test_a_variable_two_concepts_collect_for_two_tests_gets_a_value_list(self, linked):
        _, dds, _ = linked
        vs = _groups(dds)["IG.VS"]
        value_lists = {s["OID"]: s for s in vs["slices"]}
        assert set(value_lists) == {"VL.VS.VSPOS", "VL.VS.VSORRES", "VL.VS.VSORRESU"}
        vspos = value_lists["VL.VS.VSPOS"]
        assert vspos["wasDerivedFrom"] == "IT.VS.VSPOS" and vspos["type"] == "ValueList"
        assert [i["OID"] for i in vspos["items"]] == ["IT.VS.VSPOS.SYSBP", "IT.VS.VSPOS.DIABP"]
        sysbp = vspos["items"][0]
        assert sysbp["applicableWhen"] == ["WC.VS.VSTESTCD.SYSBP"]
        assert _sources(sysbp) == ["IT.CRF.SYSBP_VSPOS"]
        assert sysbp["dataType"] == "text" and sysbp["length"] == 8   # copied from the parent

    def test_where_clauses_test_the_test_code(self, linked):
        _, dds, _ = linked
        clause = next(w for w in dds["whereClauses"] if w["OID"] == "WC.VS.VSTESTCD.DIABP")
        condition = next(c for c in dds["conditions"] if c["OID"] == clause["conditions"][0])
        assert condition["rangeChecks"] == [{"comparator": "EQ", "checkValues": ["DIABP"],
                                             "item": "IT.VS.VSTESTCD", "softHard": "Soft"}]
        # one where clause per test, shared by every value list
        assert sorted(w["OID"] for w in dds["whereClauses"]) == ["WC.VS.VSTESTCD.DIABP", "WC.VS.VSTESTCD.SYSBP"]

    def test_the_test_is_read_from_the_alias_or_the_code_list_never_the_annotation(self, linked):
        # SYSBP names its test in an SDTM alias, DIABP only by its concept code in CL.VSTESTCD
        _, dds, _ = linked
        items = _items(dds)
        assert _sources(items["IT.VS.VSORRES.DIABP"]) == ["IT.CRF.DIABP_VSORRES"]
        assert _sources(items["IT.VS.VSORRES.SYSBP"]) == ["IT.CRF.SYSBP_VSORRES"]

    def test_the_parent_gives_its_origin_and_pages_to_its_value_level_items(self, linked):
        _, dds, report = linked
        items = _items(dds)
        assert "origin" not in items["IT.VS.VSPOS"]
        assert items["IT.VS.VSPOS.SYSBP"]["origin"][0]["documents"][0]["pages"] == [3]
        assert items["IT.VS.VSPOS.SYSBP"]["origin"][0]["type"] == "Collected"
        assert "IT.VS.VSPOS" in report["parentOriginsDropped"]
        # a Protocol parent's value-level items are Assigned from the field that implies them
        assert items["IT.VS.VSORRESU.SYSBP"]["origin"][0] == {
            "type": "Assigned", "source": "Sponsor", "sourceItems": [{"item": "IT.CRF.SYSBP_VSORRESU"}]}

    def test_the_fields_links_point_at_the_value_level_items(self, linked):
        _, dds, _ = linked
        field = _field(dds, "IT.CRF.SYSBP_VSPOS")
        assert field["crfSdtmTarget"]["links"][0]["item"] == "IT.VS.VSPOS.SYSBP"
        assert field["crfSdtmTarget"]["items"] == ["IT.VS.VSPOS.SYSBP"]
        # the link that named a value-level item before it existed now names a real one
        assert _field(dds, "IT.CRF.SYSBP_VSORRES")["crfSdtmTarget"]["links"][0]["item"] == "IT.VS.VSORRES.SYSBP"

    def test_new_value_level_items_name_their_dataset_specialization(self, linked):
        _, dds, _ = linked
        refs = _items(dds)["IT.VS.VSPOS.SYSBP"]["implements"]
        assert refs == [{"uri": f"{provenance.DSS_SYSTEM}/SYSBP", "input": "IN.COSMOS",
                         "relation": "specializes", "label": "SDTM dataset specialization SYSBP"}]
        assert "coding" not in _items(dds)["IT.VS.VSPOS.SYSBP"]       # the SDTM profile allows none


class TestVariableLevel:
    def test_one_field_shared_by_several_concepts_is_one_source(self, linked):
        _, dds, report = linked
        items = _items(dds)
        assert _sources(items["IT.VS.VSDTC"]) == ["IT.CRF.VSDAT"]
        assert "VL.VS.VSDTC" not in {s["OID"] for s in _groups(dds)["IG.VS"].get("slices") or []}
        assert "IT.VS.VSDTC" not in report["multipleSources"]

    def test_the_test_code_is_not_given_the_fields_as_sources(self, linked):
        _, dds, _ = linked
        assert _sources(_items(dds)["IT.VS.VSTESTCD"]) == []

    def test_a_protocol_origin_becomes_assigned_from_the_field(self, linked):
        _, dds, report = linked
        assert _items(dds)["IT.VS.VSCAT"]["origin"] == [
            {"type": "Assigned", "source": "Sponsor", "sourceItems": [{"item": "IT.CRF.VSCAT"}]}]
        assert "IT.VS.VSCAT" in report["protocolToAssigned"]

    def test_several_sources_nothing_tells_apart_are_reported(self, linked):
        _, dds, report = linked
        assert _sources(_items(dds)["IT.DM.BRTHDTC"]) == ["IT.CRF.BRTHDAT", "IT.CRF.BRTHTIM"]
        assert report["multipleSources"] == {"IT.DM.BRTHDTC": ["IT.CRF.BRTHDAT", "IT.CRF.BRTHTIM"]}

    def test_a_link_to_an_item_the_instance_lacks_is_repointed(self, linked):
        _, dds, report = linked
        link = _field(dds, "IT.CRF.BRTHDAT", "IG.CON.DM")["crfSdtmTarget"]
        assert link["links"][0]["item"] == "IT.DM.BRTHDTC" and link["items"] == ["IT.DM.BRTHDTC"]
        assert report["linksRepointed"] == {"IT.CRF.BRTHDAT": {"IT.DM.BRTHDTC.X": "IT.DM.BRTHDTC"}}


class TestUnmatched:
    def test_a_target_the_define_lacks_is_reported_not_dropped(self, linked):
        linker, _, report = linked
        assert report["unmatched"] == {
            "IT.CRF.SYSBP_VSNAM": {"VS.VSNAM": "the Define has no VS.VSNAM"},
            "IT.CRF.LBNAM": {"LB.LBNAM": "the Define has no LB dataset"},
        }
        assert linker.open_items()["unmatched"] == 2
        assert report["summary"]["unmatchedFields"] == 2


class TestDerived:
    def test_method_parameters_bind_the_items_they_read(self, linked):
        _, dds, report = linked
        items = _items(dds)
        assert items["IT.VS.VSSEQ"]["origin"][0]["sourceItems"] == [
            {"item": "IT.VS.USUBJID", "parameter": "USUBJID"},
            {"item": "IT.VS.VSTESTCD", "parameter": "--TESTCD"}]          # --TESTCD is VS's VSTESTCD
        assert report["derivedBound"]["IT.VS.VSDY"] == {"VSDTC": "IT.VS.VSDTC", "RFSTDTC": "IT.DM.RFSTDTC"}
        assert report["derivedBound"]["IT.VS.VSSTRESN"] == {"VSORRES": "IT.VS.VSORRES"}

    def test_a_placeholder_method_leaves_its_item_unbound(self, linked):
        _, _, report = linked
        assert report["derivedUnbound"] == {"IT.VS.VSLOBXFL": {
            "method": "MT.VS.VSLOBXFL", "reason": "the method has no parameters"}}

    def test_a_field_that_targets_a_derived_item_with_no_bound_source_becomes_its_source(self, linked):
        _, dds, report = linked
        assert _items(dds)["IT.VS.VSBLFL"]["origin"][0]["sourceItems"] == [{"item": "IT.CRF.SYSBP_VSBLFL"}]
        assert report["derivedTargets"]["IT.VS.VSBLFL"] == {
            "origin": "Derived", "fields": ["IT.CRF.SYSBP_VSBLFL"], "linked": True}


class TestProvenance:
    def test_the_run_is_recorded_and_what_it_changed_is_stamped(self, linked):
        _, dds, _ = linked
        run = next(a for a in dds["generation"] if a["OID"] == provenance.GEN_LINKER)
        assert run["informedBy"] == ["GEN.DDE.METHODS"]
        assert set(run["used"]) == {"IN.DDS.LINKER", "IN.COSMOS"}
        source = next(i for i in dds["inputs"] if i["OID"] == "IN.DDS.LINKER")
        assert source["type"] == "DDS Instance" and source["checksum"].startswith("sha256:")
        items = _items(dds)
        for oid in ("IT.VS.VSPOS.SYSBP", "IT.VS.VSDTC", "IT.VS.VSSEQ"):
            assert provenance.GEN_LINKER in items[oid]["generatedBy"], oid
        assert "generatedBy" not in items["IT.VS.USUBJID"]

    def test_nothing_is_written_as_null(self, linked):
        _, dds, _ = linked
        assert "null" not in json.dumps(dds)


def test_the_output_must_differ_from_the_input(dds_file):
    with pytest.raises(LinkerError, match="must differ"):
        Linker(str(dds_file), str(dds_file))


def test_two_runs_write_the_same_lineage(dds_file, tmp_path):
    outputs = []
    for n in (1, 2):
        linker = Linker(str(dds_file), str(tmp_path / f"out{n}.json"))
        linker.process()
        linker.save()
        dds = json.loads((tmp_path / f"out{n}.json").read_text())
        dds.pop("generation")                     # timestamps differ
        outputs.append(dds)
    assert outputs[0] == outputs[1]


def test_the_command_line(dds_file, tmp_path):
    out, report = tmp_path / "linked.json", tmp_path / "report.yaml"
    completed = subprocess.run([sys.executable, "-m", "loaders.linker", "--dds_in", str(dds_file),
                                "--dds_out", str(out), "--report", str(report)],
                               cwd=SRC_DIR, capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr
    assert "Linker summary" in completed.stdout
    assert yaml.safe_load(report.read_text())["summary"]["valueListsCreated"] == 3
