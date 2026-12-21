# DDS CRF Profile

The DDS profile for CRF metadata: the authoring contract for `crf_loader.py` and the validation
overlay for `crf_generator.py`. The three files are **copies of the DataExchange-DDS profile**
(`profiles/crf/` on its traceability branch, commit dc40474, 2026-12-20). Do not edit them here:
change them upstream and copy them again.

| File | Role |
|---|---|
| `profile.yaml` | the LinkML differential: what the profile tightens in `dds.yaml`, and its extension slots |
| `snapshot.yaml` | the base model with the differential applied (`profiles/dds_profile_snapshot.py`) |
| `crf.schema.json` | the JSON Schema generated from the snapshot (draft 2019-09, closed); what `--validate` runs |

The profile's id is `https://cdisc.org/dds/profiles/crf`; an instance claims it as
`https://cdisc.org/dds/profiles/crf/1.0` in its root `profile` list. The CRF loader writes that
claim, and the Define-XML SDTM claim `https://cdisc.org/dds/profiles/define-xml/sdtm/1.0` beside
it, since a combined instance carries both stages.

What the schema requires that the hand-written schema it replaced did not: the root claim,
`inputs`, `generation` and `creationDateTime`; `implementsConcept` and `items` on every Concept
group, and `slices` on every Form; one `coding` object per code list item; at least one
`codeListItems` entry per code list; `aliases` as `Alias` objects. The retired
`crfSpecializationRef` and `crfActivityRef` slots are gone: the loader writes `implements`
references to the CRF specialization and the USDM activity instead.

## Extension slots

Slots annotated `dds.profile.extension: true` in `profile.yaml` are CRF additions, not part of
the base model: `crfImplementationOption`, `crfScenario`, `crfSectionInstructions`,
`crfRenderingHint` (ItemGroup); `crfSelectionType`, `crfDisplayHidden`, `crfDerived`,
`crfPrepopulatedCoding`, `crfSdtmTarget` (Item); `crfEncounterRef` (StudyEvent; a candidate to
retire in favour of `implements`).

## Validating a combined Define-XML + CRF instance

Each profile's schema is closed, so neither validates a combined instance directly. The rule is
**strip-and-validate**: validate each profile's *view* of the instance. There is no union
profile. `loaders.common.profiles.crf_view` builds the CRF view the way the DDS validator
(`dds validate`, rule CF-02) does: the header, provenance and links; only the CRF claims; the
Form, Section and Concept groups and the code lists, where clauses, conditions and methods they
use; the study events; and the standards that content references. The Define-only root slots
(`annotatedCRFs`, `analyses`, `displays`) are left out.

```python
from loaders.common.profiles import crf_view, validate_against_profile
from loaders.common.provenance import strip_nulls

errors = validate_against_profile(crf_view(strip_nulls(instance)), "crf.schema.json")
```

Every loader's `--validate` runs this. `crf_view` does not strip the Define-XML profile's
extension slots (DocumentReference `type`, `firstPage`, `lastPage`, `destination`), because they
sit on the origins of tabulation items, which the CRF view leaves out.
`profile_extension_slots` and `strip_extensions` remain for an instance that needs them.

The full check of both views, the lineage rules and the provenance rules is the DDS validator:

```bash
cd ~/src/DataExchange-DDS
PYTHONPATH=tools python -m dds validate path/to/dds.json [--format json]
```

The pipeline runs it after the linker (stage L) when it is installed as `dds` or named under
`commands: dds:` in the study YAML.

## Updating the copy

The DataExchange-DDS `copy-define.yml` workflow copies only `model/dds.yaml` to `schemas/dds`.
Until it is extended to copy `profiles/*/profile.yaml`, `snapshot.yaml` and `*.schema.json`,
copy the three files by hand from `~/src/DataExchange-DDS/profiles/crf/` and record the commit
above. `schemas/dds/dds.yaml` itself is still the generated mirror: do not edit it here.
