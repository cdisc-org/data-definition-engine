# loaders/linker: backward lineage for a combined DDS

Pipeline stage L, after the methods loader (G) and before the Define generator (H). The DDS
traceability handoff calls it W6.

The CRF loader writes **forward** lineage: each CRF field's `crfSdtmTarget` names the SDTM
variables it maps to. Define-XML and the DDS lineage rules read lineage the other way. An SDTM
item's `origin.sourceItems` names the items its value comes from. The linker writes that
**backward** lineage into the combined DDS. Both stages share one instance, so every reference
is a local OID. `dds split` (DataExchange-DDS) turns the output into a linked eCRF/SDTM pair.

`crfSdtmTarget` stays, as a rendering aid for the aCRF, and the linker keeps its links in step
with the lineage. The backward lineage is authoritative, and the validator's rule LN-11 checks
that the two agree.

## Running it

From `src/`:

```bash
python -m loaders.linker \
  --dds_in  ../output/NCT01797120/dds-methods.json \
  --dds_out ../output/NCT01797120/dds-linked.json \
  --report  ../output/NCT01797120/linker-report.yaml
```

`--dds_out` must differ from `--dds_in`, so every run links the same input again. Then check the
result with the DDS validator:

```bash
cd ~/src/DataExchange-DDS
PYTHONPATH=tools python -m dds validate ../data-definition-engine/output/NCT01797120/dds-linked.json
```

The pipeline runs both steps, the validator only when it is installed (see
[`src/pipeline`](../../pipeline/README.md)).

## What it writes

**Collected and Assigned variables.** Each CRF field becomes a source item, `{"item": "IT.CRF..."}`,
of the Define items its `crfSdtmTarget` names, through both its `links` and its `variables`.
- **Value lists (LN-10).** Several concepts can collect one variable for different tests (VSPOS
  for SYSBP, DIABP and HR). The linker splits such a variable into value-level items, each with
  a where clause on the test and its own source. The value list is a `ValueList` slice with
  `wasDerivedFrom` naming the parent item. The parent's origin and aCRF pages move to its
  value-level items. A variable that already has a value list gets its sources there.
- **One field, one source.** A field shared by several concepts, such as one date field for all
  vital signs, is one source and stays at variable level.
- **How the test is found.** Structured data only, never annotation text, in this order:
  1. the value-level items coded with the concept's SDTM dataset specialization;
  2. the specialization's fixed values: the concept's `SDTM` alias, such as `VSTESTCD = SYSBP`;
  3. the concept's biomedical concept code in the --TESTCD code list.
- **The test variable is a condition, not a target.** VSTESTCD in `VSORRES when VSTESTCD = SYSBP`
  gets no sources.
- **Origins.** A Protocol origin becomes Assigned/Sponsor, and the report lists it: the value is
  assigned from the field that implies it, such as a unit printed on the form. A new value-level
  item is Assigned when its parent is Assigned or Protocol, or when every field is Protocol.
  Otherwise it is Collected.
- **Links follow the lineage.** A field's links point at its value-level item. A link to an item
  the instance does not hold is pointed at the variable (`linksRepointed`).

**Derived variables (LN-07).** Each parameter of an item's method is resolved to an item. The
linker tries, in order:
1. the variable of that name in the item's dataset;
2. the domain-prefixed stem: `--TESTCD` and `TESTCD` resolve to VSTESTCD in VS;
3. the one other dataset that has the variable (`RFSTDTC` resolves to DM). When several datasets
   have it, DM is preferred.

The item's Derived origin then names those items as sources, each with the parameter it binds:
`{"item": "IT.VS.VSTESTCD", "parameter": "--TESTCD"}`. That way a shared method such as `MT.SEQ`
binds once per dataset. An item stays unbound, and the report lists it, when any parameter does
not resolve or the method has none (a placeholder the define patch has not answered yet).

A CRF field can also target a Derived item, such as MHENRTPT from an "ongoing" box. When the
item's method binds no source of its own, the field becomes its source. The validator then
reports the method as under-specified (LN-07), rather than the lineage as missing.

**Nothing is dropped.** The report lists what the linker cannot link:
- a target with no Define item;
- a value-level variable for a concept that names no test;
- a test that more than one value-level item admits.

## The report

`linker-report.yaml` opens with a summary. Its sections, in order:

| Section | What it lists | Open item |
|---|---|---|
| `unmatched` | field → `DATASET.VARIABLE` → why it is not linked | yes |
| `derivedUnbound` | Derived item → method and the parameters that did not resolve | yes |
| `noPages` | new Collected items without aCRF pages (the Define generator writes a page placeholder) | yes |
| `multipleSources` | variable-level Collected items with several sources and nothing structured to tell them apart, such as a date and a time concatenated into one --DTC (LN-10 stays a warning) | no |
| `linksRepointed` | field → old link target → new target | no |
| `protocolToAssigned`, `parentOriginsDropped`, `derivedTargets` | the origin changes it made | no |
| `createdValueLevel`, `createdValueLists`, `createdWhereClauses`, `linked`, `derivedBound`, `derivedKept` | what it wrote | no |

The pipeline counts the open items as `linker unmatched`, `linker derived unbound` and
`linker noPages`.

The NCT01797120 Define is built from the dataset specializations' variables alone, so some CDASH
targets have no Define item: LBNAM, LBSCAT, LBCLSIG, DSSCAT, MHSPID, MHEVDTYP, ECLOT, ECFAST,
ECDOSADJ and ECADJ. Those fields are `unmatched` until the Define carries the variables. The
validator reports each one as LN-11.

## Provenance

The linker declares the DDS it read as input `IN.DDS.LINKER` (type `DDS Instance`, with its
checksum). It records its run as `GEN.DDE.LINKER`, informed by the methods loader's run, and
using `IN.DDS.LINKER`, the CRF specializations and COSMoS. It stamps every element it created or
changed with `generatedBy: [GEN.DDE.LINKER]`.

## Tests

```bash
cd src/loaders/linker && pytest      # 20 tests, no network
```

`tests/conftest.py` builds a small combined DDS. It has VS and DM, with SYSBP and DIABP concepts
that name their test in different structured ways, a field shared by both concepts, a
date-and-time pair, Protocol fields, a target the Define lacks, and methods with and without
parameters. The tests cover value lists, where clauses, origins, link repointing, parameter
binding, the report, provenance and the command line. On the linked output, the DDS validator
reports only the four cases the fixture leaves open on purpose: LN-02 for the placeholder
method, LN-07 for a field that targets a placeholder, LN-10 for the date-and-time pair, and
LN-11 for the missing target.
