"""Tests for the Dataset-JSON shell generator (needs saxonche)."""

import json
import sys
from pathlib import Path

import pytest
from jsonschema import Draft7Validator

pytest.importorskip("saxonche")

HERE = Path(__file__).resolve().parent
PKG_DIR = HERE.parent
REPO_ROOT = PKG_DIR.parent.parent
DEFINE_FIXTURE = REPO_ROOT / "src" / "generators" / "define" / "tests" / "fixtures" / "define-360i.xml"

sys.path.insert(0, str(PKG_DIR))
import create_shells_dataset_json as dsj  # noqa: E402


@pytest.fixture(scope="module")
def shells(tmp_path_factory):
    out = tmp_path_factory.mktemp("dataset-json")
    gen = dsj.DatasetJSONGenerator(define_file=str(DEFINE_FIXTURE), output_dir=str(out))
    assert gen.process() is True
    return gen, out


def test_default_output_dir_is_repo_output_folder():
    assert Path(dsj.DEFAULT_OUTPUT_DIR) == REPO_ROOT / "output" / "dataset-json"


def test_runs_from_any_working_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    gen = dsj.DatasetJSONGenerator(define_file=str(DEFINE_FIXTURE), output_dir=str(tmp_path / "out"))
    assert gen.output_dir == str(tmp_path / "out")


def test_one_shell_per_dataset(shells):
    gen, out = shells
    files = sorted(p.stem for p in out.glob("*.json"))
    assert len(files) == gen.datasets_processed > 0
    assert "DM" in files
    assert gen.datasets_failed == 0


def test_shells_are_valid_dataset_json(shells):
    _, out = shells
    schema = json.loads((PKG_DIR / "dataset.schema.json").read_text(encoding="utf-8"))
    validator = Draft7Validator(schema)
    for path in out.glob("*.json"):
        errors = [e.message for e in validator.iter_errors(json.loads(path.read_text(encoding="utf-8")))]
        assert errors == [], f"{path.name}: {errors}"


def test_dm_shell_content(shells):
    _, out = shells
    dm = json.loads((out / "DM.json").read_text(encoding="utf-8"))
    assert dm["datasetJSONVersion"] == "1.1.0"
    assert dm["itemGroupOID"] == "IG.DM"
    assert dm["records"] == 0 and dm["rows"] == []
    studyid = next(c for c in dm["columns"] if c["name"] == "STUDYID")
    assert studyid["keySequence"] == 1
    # Length="__PLACEHOLDER__" in the fixture: left out rather than written as null
    assert "length" not in studyid
