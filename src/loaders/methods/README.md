# loaders/methods: SDTM methods for the Derived items

An enrichment loader (DDS in, DDS out): pipeline stage G, after the defaults loader (F) and before
the linker (L) and the Define generator (H). Every Define item with a Derived origin gets a `method`. It comes from a
**library of standard SDTM derivations** (`MT.SEQ`, `MT.DAYCALC`, `MT.STRESN` and so on), or, for a
study-specific derivation, from a placeholder for a person to write. Define-XML 2.1 rule 73 requires
a method on every Derived item. Once each one names a method in the DDS, the Define generator writes
MethodDefs from the DDS and no longer invents placeholders where nobody can review them.

The loader never changes an origin. A method goes only on an item another loader or a person already
made Derived, and an item that already names a method keeps it. The library belongs to the sponsor;
see [`data/methods/README.md`](../../../data/methods/README.md). The design is in
`Plan SDTM MethodDef Loader for the DDS.md`.

## Running it

From `src/`:

```bash
python -m loaders.methods \
  --dds_in  ../output/NCT01797120/dds-defaults.json \
  --dds_out ../output/NCT01797120/dds-methods.json \
  --methods ../data/methods/sdtm_methods.json [study-methods.json ...] \
  --patch_file ../data/protocols/NCT01797120/define-patch.yaml \
  --report ../output/NCT01797120/methods-report.yaml [--validate]
```

| Option | Purpose |
|---|---|
| `--dds_in`, `--dds_out` | The defaults loader's DDS and the DDS to write. They must differ, so a re-run starts from the same input. |
| `--methods` | One or more libraries; later files win. Default: `data/methods/sdtm_methods.json`. |
| `--patch_file` | The `define-patch.yaml`: its `methods` and `resources` answers are applied, then the whole file is rewritten with what is still open plus every answered value (see [The define patch](#the-define-patch)). |
| `--report` | The `methods-report.yaml` to write. |
| `--validate` | Validate the output against the CRF profile JSON Schema. That schema doesn't constrain methods; the loader's own conformance checks always run. |

A library that fails its checks, or a result that fails conformance, stops the loader with exit 1,
and nothing is written.

The pipeline (`src/pipeline`) runs it as stage G:
- its input is `dds-defaults.json` and its output `dds-methods.json`, which the linker (stage L)
  reads before stage H;
- the libraries come from `methods:` in the study's `pipeline.yaml` (default: the shared seed);
- it rewrites the study's `define-patch.yaml`; stages A and F only read the patch, so the file has
  one writer;
- `--from G` re-runs it and the Define generator after a person answers the `methods` or
  `resources` sections, or after a library changes.

## What it does, per Derived item

1. **Keeps an existing method.** An item that already names one (anything but `__PLACEHOLDER__`)
   is listed under `kept`.
2. **Finds the best assignment** (`library.py`). Assignments are named the way defaults entries
   are, and ranked the same way (`loaders/common/ranking.py`):
   - an exact name, then a longer `--` suffix, then a shorter one, then `*`;
   - then a value-level `where` that the item's where clause admits (EQ equal to the value, or IN
     listing it; `loaders/common/where_clauses.py`);
   - then a domain filter (on the dataset's `domain`: QSPH and QSSL are both QS, so a value-level
     `where` tells them apart);
   - then a later file, and a later entry.

   TSSEQ takes `MT.TSSEQ` before `--SEQ`, and SESTDTC takes `MT.SESTDTC` before `--DTC`. The BMI
   assignment (`where VSTESTCD=BMI`) reaches only the value-level VSORRES item for BMI.
3. **Copies the method into `methods` once**, however many items share it: 14 USUBJID items share
   one `MT.USUBJID`. `basis` stays in the library. The DDS requires OIDs that ODM v2.0 lacks, and
   the loader generates them: `PA.<method>.<name>`, `RV.<method>.<name>` and `FE.<method>.<n>`.
4. **Writes a placeholder** for an item no assignment matches: OID `MT.<DS>.<VAR>` (the Define
   generator's own convention, so the OID doesn't change; a value-level item keeps its suffix,
   `MT.VS.VSORRES.BMI`), name `Algorithm to derive <VAR>`, type Computation, description
   `__PLACEHOLDER__` and an empty signature.

Then the define patch answers go onto the placeholders (below). A variable Derived both on its
value-list parent and at value level gets a method at both levels (rule 73), and is reported under
`bothLevels`, because one level is usually enough.

## The define patch

A placeholder is a study-specific derivation for a person to write, so the loader lists it in
`define-patch.yaml`, the same file that holds every other open Define value:

```yaml
methods:
  MT.RS.RSLNKGRP:  # used by IT.RS.RSLNKGRP
    name: Algorithm to derive RSLNKGRP
    type: Computation                      # Computation | Imputation
    description: Links each tumor response record to the TR records it was assessed from.
    documents:                             # optional; physical page numbers only
      - leafID: LF.RECIST
        pages: [3, 4]
resources:
  LF.RECIST:                               # each supporting PDF once, beside define.xml
    title: RECIST 1.1 derivations
    href: recist-derivations.pdf
```

- The input DDS comes from the defaults loader and has no placeholders, so every run makes them
  again and then applies the answers. A placeholder takes every answered field that differs from
  its own; a method that already has a description (a library method) is never changed.
- An answered leaf becomes a DDS root `resources` DocumentReference, which the Define generator
  writes as a `def:leaf`. A document whose leaf has no title and href yet waits, and the leaf is
  listed open with `__PLACEHOLDER__` values.
- A string page (a named destination) or a document without a `leafID` stops the run: named
  destinations wait for the upstream `DocumentReference` change (methods plan M6).
- The rewrite keeps a method answer while the DDS has the method or a Derived item that would get
  that placeholder OID, and a leaf while a kept method references it. Stage A ignores both sections.
  A standalone defaults rewrite carries their answers over; in the pipeline the defaults loader
  runs with `--patch_read_only` and does not rewrite the file.
- The summary's `open define patch methods` is what the pipeline counts as `define patch open
  methods`; `--strict` fails while it is not zero.

## Conformance

`conformance.py` checks the DDS the loader is about to write against the Define-XML 2.1 rules that
concern methods, plus what ODM v2.0 needs:

| Rule | Check |
|---|---|
| 73 | Every Derived item has a `method` |
| 74 | Every `method` names an OID in `methods` |
| 56, 210 | Every method has a non-empty `description` (a placeholder is an open item, not a failure) |
| 208, 209 | Every method's `type` is Computation or Imputation |
| 221 | Every expression has a `context` |
| 42, 43 | Every document a method references names a leaf, defined in `resources`, the legacy `documents` or `annotatedCRFs` |
| ODM v2.0 | Every method has a `signature`; every expression has exactly one of `expression` or `externalCodeLib` |

Each method OID must also appear only once. The checks cover methods already in the input DDS too,
so a method a person wrote with type Analysis stops the run.

## The report

`methods-report.yaml` is generated on every run, and nothing in it needs an answer:

| Section | Contents |
|---|---|
| `assigned` | Each library method attached, with the assignment that chose it and the items it serves |
| `placeholders` | Each method whose description is still `__PLACEHOLDER__`, with its items |
| `answered` | Each placeholder method (and leaf) filled from the define patch, with the fields filled |
| `openLeaves` | Leaves a method answer references that still need a title and href |
| `kept` | Derived items that already named a method |
| `bothLevels` | Variables Derived at both the value-list parent and value level |
| `unmatched` | Library assignments no item used: a typo, content the study doesn't have, or an assignment a later file outranks |
| `unreferenced` | Methods already in the input DDS that no item names |

## NCT01797120 (2026-11-20)

On `dds-defaults.json` rebuilt with the SE defaults (open item 1), 71 items are Derived. 52 get
12 library methods: USUBJID 14, --SEQ 13, --STRESC 7, --STRESN 6, --LOBXFL 5, and one each for
TSSEQ, AESTDY (`MT.DAYCALC`), EPOCH, SESTDTC, SEENDTC, SVSTDTC and SVENDTC. The other 19 get
placeholders:
- RSLNKGRP, TRLNKID and TRREFID, which are study-specific;
- 16 timing and dose variables in AE, CM, EC and MH (--ENRF, --STRF, --STRTPT, --ENRTPT, --STTPT,
  --ENTPT, --DOSE, --DOSTXT). They are Derived because the aCRF says Derived/Sponsor, and their
  pins in `origin-review.yaml` are still open. If a person pins them to another origin, the
  placeholders go back down to 3.

The Define generator then writes 31 MethodDefs and makes no placeholders of its own.

**End to end (2026-11-24),** in a scratch copy of the study, after answering all 19 placeholders in
the define patch and running the pipeline `--from G`: define.xml has 31 MethodDefs, none a
placeholder. The defineutils conformance rules about methods and their leaves (42, 43, 56, 73, 74,
205-210, 216, 218, 219, 221, 248, 259) all pass. The XSD errors and the other failing rules are
open lengths and origins, and Define loader issues (`FIXES.md` §6.2), none about methods.

## Validation against CDISC define.xml files

The seed is checked against two CDISC define.xml files and a hand-built DDS. The fixtures, how to
rebuild them, and the full results are in [`tests/fixtures/README.md`](tests/fixtures/README.md).
- **SDTM-MSG v2.0:** the seed alone gives 77 of its 91 Derived items MSG's own method. With the
  study file `tests/fixtures/msg_v2_methods.json` listed after the seed, all 91 match, with MSG's
  29 methods in MSG's wording.
- **CDISC 2019 Define-XML 2.1 SDTM example:**
  - 20 of its 49 Derived items get the example's method;
  - 14 get the same algorithm under a shared OID (per-domain --DY, --STRESC and --STRESN);
  - 1 gets a different method (BMI, which the example derives in VSSTRESN);
  - 14 become placeholders (--BLFL, EXTRT, EXDOSE, EXDOSU, RDOMAIN, QVAL).
- **The hand-built DDS** (DM, value-level BMI, an ISO 8601 VSDTC) gets a seed method on all 18
  Derived items. Its define.xml passes the XSD and all 197 rules defineutils evaluates.

## Provenance

Each run declares the method libraries it read (`IN.METHODS.1`, `IN.METHODS.2`, ... in the order
given, each named by its file's `name`, versioned by the start of its checksum) and, when it
exists, the define patch (`IN.PATCH.DEFINE`). It records a `generation` activity
`GEN.DDE.METHODS` informed by the defaults loader's run, and stamps every method it created and
every item it gave a method with `generatedBy: [GEN.DDE.METHODS]`. Two runs on the same input
write the same DDS apart from `inputs` and `generation` (the patch's checksum and the run's
times). The linker (stage L) reads its output and binds each method's parameters to source
items.

## Tests

```bash
cd src/loaders/methods && pytest    # 169 tests, no network
```

| File | Covers |
|---|---|
| `test_library.py` | Loading, layering and refusals; the DDS copy and its OIDs; the PR-DDS-3 slot names pinned |
| `test_seed_odm20.py` | Every seed method as an ODM v2.0 MethodDef, validated against `schemas/odm/2.0/ODM.xsd` |
| `test_matching.py` | The shared ranking, `where`, the seed's assignments, layering |
| `test_loader.py` | Who gets which method, placeholders, the report, the outputs |
| `test_conformance.py` | One failing case per rule; a failure stops the loader before it writes |
| `test_patch.py` | The define patch loop: placeholders listed, answers applied, leaves, the rewrite |
| `test_oracle.py` | The MSG v2 and CDISC 2019 oracles, and the hand-built DM/BMI/ISO 8601 fixture |
| `test_define_output.py` | The hand-built fixture and the MSG oracle through the Define generator, the XSD and defineutils conformance (subprocesses, as stages G and H) |
