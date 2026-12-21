"""The ``implements`` references the CRF loader writes (DDS traceability W5, plan section 6.4).

Each reference names the declared standard or input it belongs to (rule MP-01), so a reference is
written only when its standard or input is declared in the instance:

* a Form implements its USDM Activity, a fragment of the USDM input's href (``IN.USDM``);
* a Concept group implements its CDISC Library CRF specialization (``IN.LIB.CRF``; this replaces
  the retired ``crfSpecializationRef``), its COSMoS biomedical concept and SDTM dataset
  specialization (``IN.COSMOS``, when the Define loader declared it), and its USDM biomedical
  concept;
* a CRF field implements its CDASHIG field (``STD.CDASHIG``) and the property of its concept's
  USDM biomedical concept that it collects;
* a study event implements its USDM Encounter and the scheduled activity instance its timing
  comes from.
"""
from __future__ import annotations

from typing import Any

from ...common import provenance
from ..constants import BC_SYSTEM, CRF_SPEC_SYSTEM, LIBRARY_BASE, SDTM_DSS_SYSTEM, STD_CDASHIG_OID


class Refs:
    """Builds the external references for one CRF loader run."""

    def __init__(self, usdm_href: str | None = None, inputs: set[str] | None = None,
                 standards: set[str] | None = None) -> None:
        """
        :param usdm_href: the declared USDM input's href; USDM ids are fragments of it
        :param inputs: the OIDs of the inputs the instance declares
        :param standards: the OIDs of the standards the instance declares
        """
        self.usdm_href = usdm_href
        #: the OID of the declared USDM input (IN.USDM unless the loaders read different files)
        self.usdm_oid = provenance.IN_USDM
        self.inputs = inputs or set()
        self.standards = standards or {STD_CDASHIG_OID}

    def usdm(self, element_id: str | None, label: str | None = None) -> dict[str, Any] | None:
        if not element_id or not self.usdm_href or self.usdm_oid not in self.inputs:
            return None
        return provenance.ref(f"{self.usdm_href}#{element_id}", input=self.usdm_oid,
                              label=f"USDM {element_id}" + (f" ({label})" if label else ""))

    def crf_specialization(self, crf_group_id: str | None) -> dict[str, Any] | None:
        if not crf_group_id or provenance.IN_CRF_SPEC not in self.inputs:
            return None
        return provenance.ref(f"{CRF_SPEC_SYSTEM}/{crf_group_id}", input=provenance.IN_CRF_SPEC,
                              label=f"CRF specialization {crf_group_id}")

    def biomedical_concept(self, code: str | None, decode: str | None = None) -> dict[str, Any] | None:
        if not code or provenance.IN_COSMOS not in self.inputs:
            return None
        return provenance.ref(f"{BC_SYSTEM}/{code}", input=provenance.IN_COSMOS,
                              label=f"Biomedical concept {code}" + (f" ({decode})" if decode else ""))

    def dataset_specialization(self, dss_id: str | None) -> dict[str, Any] | None:
        if not dss_id or provenance.IN_COSMOS not in self.inputs:
            return None
        return provenance.ref(f"{SDTM_DSS_SYSTEM}/{dss_id}", input=provenance.IN_COSMOS,
                              label=f"SDTM dataset specialization {dss_id}")

    def cdashig_field(self, field: dict[str, Any] | None, domain: str | None,
                      variable: str | None) -> dict[str, Any] | None:
        """The CDASHIG field the Library lookup matched (its ``_links.self.href``)."""
        href = (((field or {}).get("_links") or {}).get("self") or {}).get("href")
        if not href or STD_CDASHIG_OID not in self.standards:
            return None
        name = (field or {}).get("name") or variable
        version = href.split("/mdr/cdashig/", 1)[-1].split("/", 1)[0].replace("-", ".") \
            if "/mdr/cdashig/" in href else ""
        label = f"CDASHIG {version} {domain + '.' if domain else ''}{name}".replace("  ", " ")
        return provenance.ref(f"{LIBRARY_BASE}{href}", standard=STD_CDASHIG_OID, label=label)


def add(element: dict[str, Any], *references: dict[str, Any] | None) -> None:
    """Add the references that could be built to an element's ``implements``."""
    for reference in references:
        if reference:
            provenance.add_implements(element, reference)
