"""The Define loader's DDS traceability output (handoff W0/W5): claims, inputs, the generation
activity, implements references in place of item codings, and the class names Define-XML allows."""
import copy
import json

import create_define_json  # noqa: F401  (importing it puts src/ on sys.path)
from loaders.common import provenance

from .test_mocked_api import MOCK_VS_DATASET

DSS = provenance.DSS_SYSTEM


def _with_one_value_level_item(processor):
    processor.template["standards"] = [
        {"OID": "STD.SDTMIG", "name": "SDTMIG", "type": "IG", "version": "3.4", "status": "Final"}]
    processor.dataset_paths = {"VS": "/mdr/sdtmig/3-4/datasets/VS"}
    processor.dss_meta = {"SYSBP": {"package": "2025-10-31", "bcs": ["BiomedicalConcept_1"]}}
    processor.item_groups = [{
        "OID": "IG.VS", "name": "VS", "domain": "VS", "standard": "STD.SDTMIG",
        "items": [{"OID": "IT.VS.VSORRES", "name": "VSORRES", "dataType": "text", "length": 20}],
        "slices": [{"OID": "VL.VS.VSORRES", "type": "ValueList", "wasDerivedFrom": "IT.VS.VSORRES",
                    "items": [{"OID": "IT.VS.VSORRES.SYSBP", "name": "VSORRES", "dataType": "text",
                               "length": 20, "coding": [{"code": "SYSBP", "codeSystem": DSS}]}]}],
    }]
    processor.where_clauses, processor.conditions, processor.code_lists_map = [], [], {}
    return processor


def test_the_run_records_its_claims_inputs_and_activity(processor):
    processor = _with_one_value_level_item(processor)
    processor.record_provenance()
    template = processor.template
    assert provenance.SDTM_CLAIM in template["profile"]
    assert provenance.LEGACY_DEFINE_CLAIM not in template["profile"]
    inputs = {i["OID"]: i for i in template["inputs"]}
    assert inputs["IN.USDM"]["checksum"].startswith("sha256:")
    assert inputs["IN.COSMOS"]["version"] == "2025-10-31"          # the dataset specializations' package
    assert all(i["type"] in provenance.INPUT_TYPES for i in inputs.values())
    (run,) = template["generation"]
    assert run["OID"] == provenance.GEN_DEFINE and run["toolVersion"] == "unreleased"
    assert set(run["used"]) == set(inputs)


def test_items_implement_their_variable_and_specialization_instead_of_a_coding(processor):
    processor = _with_one_value_level_item(processor)
    processor.record_provenance()
    group = processor.item_groups[0]
    vl_item = group["slices"][0]["items"][0]
    assert "coding" not in vl_item                                 # the SDTM profile allows none
    uris = [r["uri"] for r in vl_item["implements"]]
    assert "https://library.cdisc.org/api/mdr/sdtmig/3-4/datasets/VS/variables/VSORRES" in uris
    assert f"{DSS}/SYSBP" in uris
    assert provenance.dss_ids(vl_item) == ["SYSBP"]                 # still readable by the CRF loader
    assert group["implements"][0]["standard"] == "STD.SDTMIG"
    assert provenance.GEN_DEFINE in vl_item["generatedBy"]


def test_the_saved_dds_has_no_null(processor, tmp_path):
    processor = _with_one_value_level_item(processor)
    processor.item_groups[0]["items"][0]["significantDigits"] = None
    processor.output_template = str(tmp_path / "define.json")
    processor.template["itemGroups"] = processor.item_groups
    processor.save_output()
    saved = json.loads((tmp_path / "define.json").read_text())
    assert "null" not in json.dumps(saved)


def test_a_hyphenated_class_title_becomes_the_define_xml_class_name(processor):
    dataset = copy.deepcopy(MOCK_VS_DATASET)
    dataset["_links"]["parentClass"]["title"] = "Special-Purpose"
    processor.datasets_dict = {"VS": {}}
    processor.global_codelist_terms = {}
    processor._process_standard_dataset("VS", dataset, "STD.SDTMIG")
    assert processor.item_groups[0]["observationClass"]["name"] == "SPECIAL PURPOSE"
