# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project purpose

The Data Definition Engine (DDE) is part of the CDISC 360i program. It populates the Data Definition Specification (DDS) JSON model with study metadata, then uses that model to generate study artifacts (Define-XML v2.1, ODM CRFs, Dataset-JSON shells, Trial Design datasets). The architecture is **loaders → DDS JSON → generators**: the DDS JSON file is the contract between the two halves of the system.

## Repository layout

Eight programs live in `src/` — six loaders and two generators — plus the driver that runs them in order:

- `src/define-xml/` — **Define loader**. `create_define_json.py` reads a USDM JSON study design, calls the CDISC Library API for Biomedical Concepts and Dataset Specializations, and writes a Define-JSON file. Validation is against `define.yaml` (a LinkML/YAML schema). Unique structural feature: variable-level metadata is stored as `slices` *inside* each itemGroup, rather than as separate `DataSpecialization` itemGroups.
- `src/loaders/crf/` — **CRF loader**. `crf_loader.py` is an *enrichment* loader: DDS in → DDS out. It reads the Define DDS plus the USDM, resolves each Biomedical Concept to a CRF Specialization, enriches it from CDASHIG and CDASH CT, and writes a **combined DDS** carrying both Define-XML and CRF metadata. Shared utilities live in `src/loaders/common/`.
- `src/loaders/pagerefs/` — **Pagerefs loader** (Stage E). Another enrichment loader: it reads the `acrf.pagerefs.json` crfutils `crfpdf` writes beside the annotated CRF and writes each Define item's `origin` with its aCRF pages (`origin[].documents[].pages`). It refuses a pagerefs file that does not belong to its DDS and CRF (crf sha256, header OIDs, PDF name) and writes `origin-review.yaml`.
- `src/loaders/defaults/` — **Defaults loader** (Stage F). It fills what is still unfilled from a dictionary of well-known defaults (`data/defaults/well_known_defaults.json`, schema `schemas/defaults/defaults.schema.json`; sponsor-editable, later files win), never changes a value another loader wrote, and writes `defaults-report.yaml`. Run on its own it rewrites `define-patch.yaml` with what is still open plus every answered value; the pipeline passes `--patch_read_only`, which applies the answers without rewriting it.
- `src/loaders/methods/` — **Methods loader** (Stage G). The last loader that fills Define metadata: it gives every Derived Define item a `method` from a library of standard SDTM derivations (`data/methods/sdtm_methods.json`, schema `schemas/methods/methods.schema.json`; sponsor-editable, later files win) or a placeholder method for a person to write, applies the define patch's `methods` and `resources` answers, rewrites `define-patch.yaml` (its one writer in the pipeline), and writes `methods-report.yaml`.
- `src/loaders/linker/` — **Linker** (Stage L, between G and H). It writes the backward lineage into the combined DDS: each SDTM item's `origin.sourceItems` names the CRF fields it comes from (value lists with where clauses on --TESTCD where the source depends on the test), and each Derived item's names the items its method's parameters read (`SourceItem.parameter`). It reports what it cannot link (`linker-report.yaml`) rather than dropping it.
- `src/pipeline/` — **the driver**. `python -m pipeline --study data/protocols/<study>/pipeline.yaml` runs stages A (Define loader) → B (CRF loader) → C (CRF generator) → D (crfutils crfvalidate/crfpdf) → E (pagerefs loader) → F (defaults loader) → G (methods loader) → L (linker, then `dds validate` when installed) → H (Define generator + defineutils), each as a subprocess in its own folder, and ends with the open review items (`--strict` fails while any is open).
- `src/generators/define/` — **Define generator**. `define_generator.py` reads a DDS JSON file and emits Define-XML v2.1 using `odmlib`.
- `src/generators/crf/` — **CRF generator**. `crf_generator.py` reads a DDS JSON file and emits ODM v1.3.2 or v2.0 CRFs. SDTM mapping annotations are always embedded, so one file is both the blank CRF and the aCRF; which you see is a rendering choice, not a different document. Requires **odmlib >= 0.2.1**.

Each has an **independent `requirements.txt`** and is run from its own directory.

The **combined DDS is the contract**: each generator reads the whole file and ignores the sections it does not own. The Define generator skips `Form`/`Section`/`Concept` item groups and `studyEvents`; the CRF generator skips tabulation datasets, conditions, whereClauses and methods.

Import style differs between the older and newer packages, and this matters when running them. `src/define-xml/` and `src/generators/define/` use **flat top-level imports** (`import items`) and only work with their own directory as the working directory. `src/loaders/` and `src/generators/crf/` are **real packages** with absolute imports; their entry points put `src/` on `sys.path`, so they run either as a script from their own directory or as `python -m loaders.crf.crf_loader` from `src/`.

## Common commands

### Generator (`src/generators/define/`)

```bash
# Run the generator
python define_generator.py -t ./tests/fixtures/define-360i.json -d ./tests/fixtures/define-360i.xml

# Generate and schema-validate in one step
python define_generator.py -t ./tests/fixtures/define-360i.json -d out.xml --validate

# Run all tests (pytest config in pytest.ini, testpaths=tests)
cd src/generators/define && pytest

# Run a single test
cd src/generators/define && pytest tests/test_define_generator.py::TestDefineGeneratorIntegration::test_generate_xml_from_main_sample

# Validate Define-XML output externally
python3 -m defineutils.validate -d define-360i.xml
xmllint --schema ~/src/schemas/DefineV219/schema/cdisc-define-2.1/define2-1-0.xsd ./tests/fixtures/define-360i.xml --noout
```

Tests `chdir` to `src/generators/define/` because the package uses **flat top-level imports** (`import items`, `import codeLists`, ...) rather than package-relative imports — running pytest from any other directory will fail to import.

### CRF generator (`src/generators/crf/`)

```bash
cd src/generators/crf

# ODM 2.0 and ODM 1.3.2 from the same combined DDS
python crf_generator.py -t ../../../output/NCT01797120-dds-crf.json \
    -o ../../../output/crf-2.0.xml   --odm-version 2.0   --validate
python crf_generator.py -t ../../../output/NCT01797120-dds-crf.json \
    -o ../../../output/crf-1.3.2.xml --odm-version 1.3.2 --validate

cd src/generators/crf && pytest        # 85 tests (5 need saxonche)

# re-apply the shape fixes to the fixture after editing the script (it is idempotent)
python src/generators/crf/tests/fixtures/normalize_dds_360i_crf.py     # from the repo root

# Independent schema check against the vendored XSDs
xmllint --noout --schema schemas/odm/2.0/ODM.xsd        output/crf-2.0.xml
xmllint --noout --schema schemas/odm/1.3.2/ODM1-3-2.xsd output/crf-1.3.2.xml
```

`--validate` runs odmlib validation (element order, OID integrity, conformance) *and* the ODM XSD that odmlib bundles — they catch different classes of defect, so both run.

### CRF loader (`src/loaders/crf/`)

Requires `CDISC_API_KEY`. Runs *after* `create_define_json.py`, taking its output as input.

```bash
cd src/loaders/crf

python crf_loader.py \
  --dds_in   ../../../output/NCT01797120-dds.json \
  --usdm_file ../../../data/protocols/NCT01797120/NCT01797120-latest.json \
  --dds_out  ../../../output/NCT01797120-dds-crf.json \
  --crf_spec_file ../../../data/crf_specializations/cdisc_crf_specializations_draft.csv \
  --cdashig 2.3 --cdashct 2026-03-27 \
  --patch_file ../../../output/crf-refinement.yaml --validate --debug

cd src/loaders/crf && pytest           # 166 tests, no network
```

Library responses are cached on disk under `.cache/cdisc_library/` (`--no_cache` to bypass), which makes the refinement loop free after the first run.

### Pipeline (`src/pipeline/`), pagerefs loader (`src/loaders/pagerefs/`), defaults loader (`src/loaders/defaults/`), methods loader (`src/loaders/methods/`) and linker (`src/loaders/linker/`)

```bash
cd src
python -m pipeline --study ../data/protocols/NCT01797120/pipeline.yaml            # stages A-G, L, H
python -m pipeline --study ../data/protocols/NCT01797120/pipeline.yaml --from E   # after answering origin-review.yaml
python -m pipeline --study ../data/protocols/NCT01797120/pipeline.yaml --from F   # after answering define-patch.yaml or editing a defaults dictionary
python -m pipeline --study ../data/protocols/NCT01797120/pipeline.yaml --from G   # after answering only its methods/resources, or editing a method library
python -m pipeline --study ../data/protocols/NCT01797120/pipeline.yaml --from L   # link again (and generate define.xml)
python -m loaders.defaults --dds_in ../output/NCT01797120/dds-origin.json --dds_out /tmp/dds-defaults.json \
    --report /tmp/defaults-report.yaml   # standalone; add --patch_file to rewrite a define patch
python -m loaders.methods --dds_in ../output/NCT01797120/dds-defaults.json --dds_out /tmp/dds-methods.json \
    --report /tmp/methods-report.yaml --patch_file /tmp/define-patch.yaml   # standalone
python -m loaders.linker --dds_in ../output/NCT01797120/dds-methods.json --dds_out /tmp/dds-linked.json \
    --report /tmp/linker-report.yaml     # standalone
cd ~/src/DataExchange-DDS && PYTHONPATH=tools python -m dds validate /tmp/dds-linked.json   # the DDS validator
cd src/pipeline && pytest           # 16 tests, stages stubbed; G, L and H also run for real
cd src/loaders/pagerefs && pytest   # 22 tests, no network
cd src/loaders/defaults && pytest   # 73 tests, no network
cd src/loaders/methods && pytest    # 169 tests, no network; MSG v2 and CDISC 2019 oracles
cd src/loaders/linker && pytest     # 20 tests, no network
```

Stage D needs crfutils (`crfvalidate`, `crfpdf`) on `PATH` or named under `commands:` in the study YAML. The review files (`define-patch.yaml`, `crf-refinement.yaml`, `origin-review.yaml`) sit beside the study YAML; generated files go to `output_dir`. The define patch has one writer: stage A applies it but writes its full list to `output_dir/define-patch-stageA.yaml`, stage F applies it with `--patch_read_only`, and stage G rewrites it (a run that stops before G leaves it as it was). `defaults:` and `methods:` in the study YAML list the defaults dictionaries and the method libraries (default: the shared one of each). `commands: dds:` names the DDS validator (default `dds` when on `PATH`; `""` turns it off); its failure is an open item.

### Loader (`src/define-xml/`)

Requires `CDISC_API_KEY` (env var, `.env` file, or `--cdisc_api_key`).

```bash
python create_define_json.py \
  --usdm_file ../../data/protocols/NCT01797120/NCT01797120-latest.json \
  --output_template define.json \
  --sdtmct 2025-09-26 \
  --validate --validation_report validation_report.xlsx
```

`--debug` writes intermediate dictionaries (`debug_*.json`) to the working directory. They are the fastest way to tell a USDM parsing miss from a CDISC Library miss: an empty `debug_bc_dict.json` or `debug_test_dict.json` alongside a large `debug_dataset_data.json` means specializations were fetched but no value-level metadata was derived from them.

Note the loader uses **jmespath**, not JSONata — only four expressions, all inline in `_extract_usdm_data()` and `populate_study_elements()`. Everything else is hand-chained `dict.get()` traversal.

## Loader architecture

`USDMDefineJSONProcessor.process()` runs: `process_biomedical_concepts` → `build_vlm_lookup` → `update_datasets_dict` → `_build_global_codelist_terms` → `populate_study_elements` → `process_datasets` → `_update_subset_codelist_names` → `add_standards` → `save_output`.

### USDM producer differences

The loader must accept USDM 4.0 from more than one producing tool, and **the `usdmVersion` field does not distinguish them** — both known producers declare 4.0. Branch on the *shape* of the data, never on the version.

The two producers seen so far:

| | CDISC USDM E2J | SoA Workbench |
|---|---|---|
| Dataset specialization | in `BiomedicalConcept.reference`, package-dated | in an `extensionAttributes` entry (`url` = `SDTM_SPECIALIZATION_EXT_URL`), no package date |
| `xxTESTCD` discriminator | listed as a BC property (177/209) | never listed as a BC property (0/84) |
| Study Acronym title | present | absent — only Official Study Title |
| Timeline label | literally `"Main Timeline"` | study-specific; use the `mainTimeline` flag |

Three rules follow, and breaking any of them silently produces a structurally valid but hollow Define-JSON rather than an error:

1. **Resolve specializations through `_usdm_dataset_specialization_ids()`**, which reads the extension attribute first and falls back to `reference`. Only when it returns nothing does the CDISC Library get asked — and that fallback fans out to *every* specialization of the concept, which is why it must stay a fallback rather than the default path.
2. **Drive `_build_where_clause()` from the specialization's `comparator` variables, not from BC properties.** The specialization is the authority on what discriminates a value list. Iterating BC properties drops `WHERE xxTESTCD EQ ...` for any producer that omits the discriminator, leaving value lists keyed on their qualifier variables — output that looks complete and is wrong.
3. **Never assume a field the USDM merely *usually* fills.** `studyType`, `studyPhase`, `blindingSchema`, `plannedAge`, and `plannedEnrollmentNumber` are all `null` in SoA Workbench exports; `eligibilityCriteria`, `characteristics`, `administrations`, and `dictionaries` are all empty. Absent a Study Acronym title, `populate_study_elements()` falls back to `study.name`, then the first study identifier, then `"STUDY"` — without it the literal string `None` is interpolated into every OID.

## Defaults loader architecture

`DefaultsLoader.process()` (`src/loaders/defaults/defaults_loader.py`) applies `define-patch.yaml` answers to values still unfilled → fills each tabulation itemGroup, Define item (variable and value level), CRF Section and CRF item from the dictionary → collects what is still open. The define.xml it feeds is a **specification** made before any data exist, so the defaults are specification values (lengths are estimates the sponsor sets from the data at submission); the seed's entries each state their basis in `description`.

- **Only unfilled values change**: missing, null, `""` or `__PLACEHOLDER__`. An origin counts as unfilled only when an entry's type or source is `__PLACEHOLDER__`; a missing origin is never filled, because the pagerefs loader removes a value-list parent's origin on purpose. `length` goes only on text/integer/float items, `significantDigits` only on float, and an entry whose `dataType` disagrees with a real one contributes no type-dependent field (a reported conflict).
- **The dictionary has one section per kind of object** (`items`, `itemGroups`, `crfItems`, `crfSections`): Define-XML and ODM both call items `ItemDef`, and 33 NCT01797120 CRF item names are also Define item names. Names are exact, a suffix (`--SEQ`), or `*` (which needs `domains`). Ranking (`loaders/common/ranking.py`, shared with the methods library): exact > longer suffix > shorter suffix > `*`; then domain-filtered; then later file. Each field cascades to the next entry that sets it.
- **`loaders/common/define_patch.py`** reads, applies, collects and writes the define patch in Stage A's format, so Stage A's `--apply_patch` reads the rewritten file. It lists `length` only for text/integer/float items and skips `standard` when `standardOID` is set (both differ from Stage A, see `FIXES.md` §6.2). Answered values are carried over; answers for OIDs no longer in the DDS are dropped.
- Each Derived origin it fills needs a method: the methods loader attaches one (or, without it, the Define generator makes a MethodDef placeholder). A Collected/Investigator origin without aCRF pages is reported under `noPages` (the generator writes a page placeholder for it). CRF defaults land in `dds-defaults.json` but not in the CRF, which stage C rendered earlier.

## Methods loader architecture

`MethodsLoader.process()` (`src/loaders/methods/methods_loader.py`, pipeline stage G, after the defaults loader; it reads `dds-defaults.json` and writes `dds-methods.json`, which the linker reads) gives every Define item (variable and value level) with a Derived origin a `method`, then runs the conformance checks, and writes the DDS and `methods-report.yaml`. It never changes an origin, and an item that already names a method keeps it.

- **The library** (`library.py`, `data/methods/sdtm_methods.json`, schema `schemas/methods/methods.schema.json`; later files win) holds shared methods in the MSG v2 style and `assignments` named like defaults entries. Ranking is the defaults ranking plus a value-level `where` (`{"VSTESTCD": "BMI"}`, admitted by the item's where clause through `loaders/common/where_clauses.py`), which outranks no `where` at equal name rank. A shared method is copied into `methods` once, with `basis` dropped and the DDS-required OIDs generated (`PA.`/`RV.`/`FE.`).
- **An unmatched Derived item gets a placeholder method** `MT.<DS>.<VAR>` (the Define generator's own OID, value-level OIDs keep their suffix) with description `__PLACEHOLDER__` and an empty signature, so the generator's post-processing makes none on the loader's output.
- **`conformance.py`** checks Define-XML 2.1 rules 73, 74, 56/210, 208/209, 221 and 42/43 (a method's document names a leaf the generator writes), a signature on every method and exactly one body per expression. A failure stops the loader before it writes; a placeholder description is an open item, not a failure.
- **Validation** (`tests/fixtures/`, see its README): `oracle_from_define.py` builds a DDS without method references from a CDISC define.xml, plus the source's `ItemRef/@MethodOID` answers. On SDTM-MSG v2.0 the seed alone matches 77 of 91 Derived items, and the seed plus the study file `msg_v2_methods.json` matches all 91. The CDISC 2019 SDTM example is pinned item by item, and a hand-built DM/BMI/ISO 8601 DDS covers what neither makes Derived. `test_define_output.py` runs stages G and H as subprocesses and checks the XSD and the defineutils conformance rules (skipped without defineutils >= 0.4.0). Domain filters and the `bothLevels` parent lookup differ on purpose: filters read the itemGroup's `domain` (QSPH and QSSL are both QS), while the parent of a value list is looked up in its own itemGroup.
- **The review loop is the define patch** (`--patch_file`): `define_patch.py` has `methods` (OID -> name, type, description, `documents: [{leafID, pages}]`, physical pages only) and `resources` (leafID -> title, href: each supporting PDF once, written to DDS root `resources`). The loader applies the answers to the placeholders it just made (its input has none, so every re-run makes them again and applies the same answers), then rewrites the whole patch. A document whose leaf has no title and href yet waits, and the leaf is listed open. Stage A ignores both sections; a standalone defaults rewrite carries their answers over (a method answer is kept while some Derived item would get that placeholder OID). The pipeline counts `define patch open methods` apart from the other patch values, and `--from G` is the re-run after answering them.

## Traceability: provenance and the linker

The loaders write the DDS traceability model as they load (handoff `DataExchange-DDS/plans/DDE_TRACEABILITY_HANDOFF.md`, W0/W5/W6). The shared code is `src/loaders/common/provenance.py` (stdlib only, so the Define loader imports it too) and `dds_io.py`.

- **Every DDS a loader saves has no `null`** (`save_dds` strips them, W0) and **every document reference has an OID** (`assign_document_oids`: `DR.<item OID>`/`DR.<method OID>`). `normalize_dds` repairs the older shapes on input (origin as a dict, a list `annotatedCRFs`, coding lists, root `conceptProperties`, `standardOID`, `SPECIAL-PURPOSE`), so generators and loaders accept both.
- **Provenance per run**: each loader declares its `inputs` (a file with `checksum`, an API source with `retrieved`; `Input.type` must be a DDS InputType, `file_input` raises otherwise), adds a `generation` activity (`GEN.DDE.DEFINE`, `.CRF`, `.PAGEREFS`, `.DEFAULTS`, `.METHODS`, `.LINKER`; `toolVersion: unreleased`, `toolRevision` the commit, `used`, `informedBy` the previous run) and stamps what it wrote with `generatedBy`. The Define and CRF loaders also set the root `profile` claims (`define-xml/sdtm/1.0`, `crf/1.0`), `version`, `href` and `creationDateTime`.
- **`implements`, not codings, names a source specification**: Define items name their SDTMIG variable and COSMoS dataset specialization (the SDTM profile allows no `coding` on items; `provenance.dss_ids` reads either); forms, concepts, CRF items and study events name their USDM element, CRF specialization, biomedical concept and CDASHIG field. A Protocol-origin item names a USDM element (MP-06).
- **Validation**: every loader's `--validate` checks the CRF profile's view (`profiles.crf_view`); the CRF profile is a copy of the DDS one (`schemas/dds/profiles/crf/README.md`). The full check is the DDS validator, `dds validate`, which the pipeline runs after stage L when installed.

`Linker.process()` (`src/loaders/linker/linker.py`) groups each CRF field's targets (`crfSdtmTarget.links` and `.variables`) by SDTM variable and adds the field to the variable's origin `sourceItems`. Rules that matter:

- **The test is read from structured data, never annotation text**: value-level items coded with the concept's dataset specialization, then the concept's `SDTM` alias (`VSTESTCD = SYSBP`), then its biomedical concept code in the --TESTCD code list. A variable collected by two or more fields for two or more tests gets a value list (`VL.<DS>.<VAR>`, items `IT.<DS>.<VAR>.<TEST>`, where clauses `WC.<DS>.<TESTCD>.<TEST>`); the parent's origin moves to them. One field shared by several concepts stays at variable level. The test variable itself is a condition, never a target.
- **Origins**: Protocol becomes Assigned/Sponsor; Derived items get sources from their method's parameters (exact name, then domain stem `--TESTCD` → VSTESTCD, then the one dataset that has it, DM preferred), each with `parameter` set, so LN-07 holds for shared methods. A placeholder method (no parameters) leaves its item unbound and open.
- **Its input is the combined DDS only**: references are local OIDs; `dds split` makes linked instances and should strip the CRF's `SDTMItemOIDs` aliases, which name SDTM OIDs.
- On NCT01797120 the remaining open items are real: CDASH variables the Define lacks (LBNAM, LBSCAT, LBCLSIG, ...), placeholder methods, and date+time pairs concatenated into one --DTC (LN-10 has no value-list form for them).

## Generator architecture

`DefineGenerator.create()` runs a fixed pipeline:

1. **Load JSON** — fail fast with `sys.exit(1)` on `JSONDecodeError`.
2. **Initialize `define_objects`** — a dict of lists, one per Define-XML element type (`ItemDef`, `ItemGroupDef`, `CodeList`, `MethodDef`, `WhereClauseDef`, `ValueListDef`, `CommentDef`, `leaf`). Every loader writes into this shared dict.
3. **Dispatch sections to loaders** via the `LOADERS` registry in `define_generator.py`, in `SECTION_ORDER`. Each top-level list in the DDS JSON (`itemGroups`, `conditions`, `whereClauses`, `codeLists`, `methods`, `standards`, `annotatedCRFs`, `concepts`, `conceptProperties`, `dictionaries`, `comments`, `documents`) maps to a loader class. Study-level scalars are not dispatched: `study.Study` receives the *whole* template dict and writes `define_objects["Study"]` and `["MetaDataVersion"]`. Adding a new section means adding both a loader class and a `LOADERS` entry.
4. **Post-process** — `post_processing.PostProcessing` walks finished `define_objects` to add cross-cutting content. As a safety net it auto-creates (and logs) a `__PLACEHOLDER__` `MethodDef` and wires `MethodOID` onto the `ItemRef` for any `ItemDef` whose `Origin.Type == "Derived"` and whose ItemRef has no `MethodOID` yet; `DefineGenerator.method_summary` records them. In the pipeline it should never fire: stage H reads the linker's `dds-linked.json`, where every Derived item names a method.
5. **Build the odmlib document tree** — `_build_doc()` assembles `ODM → Study → MetaDataVersion`, attaches Standards, AnnotatedCRF, and appends each element list under `MetaDataVersion`.
6. **Write XML** via `odm.write_xml()`.

### Loader contract

All loader classes inherit from `define_object.DefineObject` (in `define_object.py`) and expose:

```python
def create_define_objects(self, template, define_objects, lang, acrf) -> None
```

`DefineObject` provides shared helpers: `require_key()` (raise `ValueError` with context for missing JSON keys), `generate_oid()` (joins descriptors with `.`, uppercases, replaces spaces with `-`), `find_object()`, and `create_external_codelist()`. Use these instead of re-implementing — error messages and OID conventions must stay consistent.

`ItemGroups` is the most complex loader: it owns the `slices` extension. For each dataset it creates an `ItemGroupDef`, delegates to `ItemRefs` and `Items` for variable details, and if the dataset has `slices` of type `ValueList`, hands them to `valueLevel.ValueLevel` to emit `ValueListDef` + `WhereClauseDef`. Domain behavior is data-driven from `constants.py` (`TRIAL_DESIGN_DOMAINS`, `NON_REPEATING_DOMAINS`).

### When the JSON model and generator drift

Both `define.yaml` (loader's schema) and the generator's loader classes encode assumptions about the DDS JSON shape. When the DDS model changes, both sides must move together — `README.md` notes the model "is still evolving." Validate generator changes against `tests/fixtures/define-360i.json` (the canonical fixture) and re-run the integration tests in `tests/test_define_generator.py`.

**The known drift cases are closed (2026-10-24)**: the current Define loader writes a real `studyName`; `concepts`/`conceptProperties` are ReifiedConcept/ConceptProperty per the DDS schema, and the generator's loaders skip them (a legacy dictionary-shaped entry still becomes an external CodeList); a combined DDS's CDASHIG standard is skipped because Define-XML 2.1 has no `Standard/@Name` for it (`constants.DEFINE_STANDARD_NAMES`). `tests/test_combined_dds.py` pins this. A combined DDS still carries placeholders (`Length`, `Origin`) until the define patch is answered, so its define.xml fails XSD validation until then. See `FIXES.md` §2.2.

**Origin pages** come from `origin[].documents[].pages` (integers; the pagerefs loader writes them): one contiguous run becomes `FirstPage`/`LastPage`, otherwise space-separated `PageRefs`. The `__PLACEHOLDER__` `PDFPageRef` is written only for a Collected/Investigator origin with no pages. Every origin `def:DocumentRef` uses the DDS annotated CRF's `leafID` (`annotatedCRFs` is one object in the Define-XML profile; the generator still reads the older one-element list). The page logic lives in `DefineObject.document_ref()`, shared with methods. **Leaves** come from `annotatedCRFs`, the legacy root `documents` and root `resources` (`documents.Resources`: entries with a `leafID`; Resource entries without one are skipped), each written once; `find_object()` matches a leaf by `ID`, since `def:leaf` has no OID.

**Methods** (`methods.py`) read the DDS `Method` shape, held in ODM v2.0 style, and downgrade it for Define-XML 2.1: inline `expressions[].expression` becomes a `FormalExpression` (`context` required), while `signature` and `externalCodeLib` expressions are dropped and counted in `method_summary`. `type` Transformation becomes Computation with a warning; Analysis, Display and anything else rule 209 rejects raise `ValueError`. The legacy flat keys (`context`, `code`, `document`, `pages`) are a fallback, and string `pages` are written as `NamedDestination`. `tests/test_methods.py` pins this.

## CRF architecture

### Loader (`crf_loader.py`)

`CrfLoader.process()` runs: normalize the input DDS → read the SoA → resolve Biomedical Concepts → select one CRF group per concept → build forms/items/codelists → build study events → assemble → validate.

Three things to know before changing it:

- **Group selection is a priority chain**, not a lookup: the USDM `crf` extension attribute, then the SDTM dataset specialization id, then the concept's C-code. Ties break on `--implementation_option` and are always recorded in the refinement file.
- **Items are inlined per concept and shared by object identity.** `ItemGroup.items` is `inlined_as_list` in the DDS model, so an item several concepts collect appears once per concept — as the *same dict*, so a later merge is visible from all of them. Two definitions of one OID merge rather than split; they split into a concept-scoped OID only on a real disagreement (different data type, codelist, prefilled value, Define links, or two questions both authored in the specialization). A differing *prompt* never splits an item.
- **Every SDTM target is linked to a Define item** (`builders/sdtm_links.py`, built from the input DDS before any CRF group is added): `crfSdtmTarget.links` (value-level by the concept's specialization id, then by where clause with "admits" semantics — EQ equal, IN listed, NE different), `crfSdtmTarget.mapping`, CDASHIG corrections (AESTDAT -> AESTDTC), and Concept `aliases` for the concept's fixed values. What cannot be linked goes to the refinement file's `mappingReview`. Stage B never creates Define items: a CRF variable the Define lacks (the Define loader only knows the dataset specializations' variables, so LBNAM, LBCLSIG, LBSCAT, MHSTRF... are missing for NCT01797120) is a review entry, not a new ItemDef.
- **Every SoA Workbench export so far has empty `activityIds`**, so no activity↔visit edge exists and every StudyEvent comes out unbound. The loader warns once and lists candidate forms per visit in the refinement YAML. Do not treat unbound events as a bug in the loader.

### Generator (`crf_generator.py`)

Mirrors `DefineGenerator.create()` — `LOADERS` + `SECTION_ORDER` + post-processing + assemble — with one addition: **`targets/`**. Every difference between ODM 1.3.2 and 2.0 lives behind the `OdmTarget` surface, so loader classes are written once. The largest is that 1.3.2 has no Section level: the tree is flattened and the section survives as `Alias Context=section`, with `Alias Context=sectionOrder` on the form.

Three odmlib behaviours the package works around, all pinned by tests — read `src/generators/crf/README.md` before touching serialization:

1. **The namespace registry is process-global and the last model import wins.** A generator that can emit both versions must re-register the URI it means before serializing, or ODM 2.0 output silently carries the 1.3.2 namespace.
2. **`getattr` on an unset list-valued odmlib child mutates element order** — it materializes the empty list at the end of `__dict__`, and order derives from that dict. Use `post_processing.peek()` for any read-only inspection.
3. **`Leaf/@xlink:href` is emitted without `xmlns:xlink`**, so the document is not well-formed until `OdmTarget.to_xml_string()` repairs it.

ODM 2.0's `Standard/@Name` enumeration has no `CDASHIG` value, so the CDASHIG standard is emitted as `Protocol/Alias Context=Standard` in both versions rather than as a native `Standard` element. `MetaDataVersion` has no `Alias` in either version; `Protocol` does.

`CodeList/@DataType` is a closed set per version (2.0: integer, decimal, text, string; 1.3.2: integer, float, text, string) and every DDS codelist — Define-side ones too — is built before pruning, so the Define loader's `float` is mapped (`constants.CODELIST_DATATYPE_20/_132`). Items emit `SDTMItemOIDs` (space-separated `DATASET.VARIABLE=OID`) and `SDTMMappingType` aliases from `crfSdtmTarget.links`/`.mapping`; `targets/base.require_unique_alias_contexts` fails on an element with two Aliases of one Context (XSD UC-ID-1/UC-IGD-4). A study event's form reference carries the form's own `mandatory`.

## For Planning and Research

For research and codebase exploration, use parallel Explore subagents by default.

## Reference docs

- `documents/Solution_Overview.md` — full architecture diagram (loaders/DDS/generators) and rationale.
- `documents/glossary.md` — CDISC and DDE terminology.
- `src/generators/define/README.md`, `src/define-xml/README.md`, `src/loaders/crf/README.md`, `src/generators/crf/README.md` — per-program usage notes.
- `DEFAULT_METADATA_LOADER.md` — the defaults loader plan: decisions, dictionary format, the seed tables with each entry's basis, and what it leaves for a person.
- `data/defaults/README.md`, `src/loaders/defaults/README.md` — the defaults dictionary (provenance, how to change it) and the loader.
- `Plan SDTM MethodDef Loader for the DDS.md`, `DDS_FOR_METHODS.md` — the methods loader plan (stage G: M0 generator, M1 library, M2 loader, M3 review loop, M4 pipeline and M5 validation done; M6 deferred) and the DDS model changes it needs (PR-DDS-3/4). `data/methods/README.md` — the SDTM method library (provenance, how to change it); `schemas/methods/methods.schema.json` freezes the PR-DDS-3 slot names until the upstream model carries them, so do not edit `schemas/dds/dds.yaml` locally.
- `src/loaders/linker/README.md` — the linker: matching rules, origins, Derived binding, the report. `~/src/DataExchange-DDS/plans/DDE_TRACEABILITY_HANDOFF.md` — the traceability work it and the provenance code implement.
- `FIXES.md` — issues found while implementing CRF generation: what was fixed, what is pre-existing and still open (including the loader/generator drift above), and what to report upstream to odmlib and the CDISC ODM team.
- `CRF_GEN_PLAN.md` — the CRF generation plan (milestones, DDS model additions, mapping tables). M0 and M2–M5 are implemented; M1 (upstream DDS PRs) and M6 (XSLT stylesheets) are not.
- `schemas/dds/profiles/crf/README.md` — the CRF profile, copied from DataExchange-DDS (do not edit the copy), and strip-and-validate of a combined DDS through `profiles.crf_view`.
- `data/crf_specializations/PROVENANCE.md` — where the draft CRF Specializations CSV came from and its known coverage gaps.
- `data/README.md` — which protocol files exist, their USDM version, and the producing tool.
- `README.md` — links to related external repos (DDS model definition, USDM loader origins, CRF generators, project wiki).
