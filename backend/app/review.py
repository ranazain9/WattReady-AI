import json
import re
import subprocess
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

from .contracts import (
    DocumentEvidence,
    ExtractedArrayFacts,
    PacketCheck,
    PacketReview,
    SolarProject,
    SourceEvidence,
)

LABELS = {
    "module_count": re.compile(r"Module count:\s*([1-9][0-9]{0,5})", re.IGNORECASE),
    "module_rating_w": re.compile(
        r"Module rating:\s*([0-9]{1,6}(?:\.[0-9]{1,3})?)\s*W", re.IGNORECASE
    ),
    "declared_dc_kw": re.compile(
        r"Declared DC capacity:\s*([0-9]{1,6}(?:\.[0-9]{1,6})?)\s*kW", re.IGNORECASE
    ),
}


def read_pages(payload: bytes) -> list[str]:
    completed = subprocess.run(
        [sys.executable, "-I", str(Path(__file__).with_name("pdf_worker.py"))],
        input=payload,
        env={},
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=8,
        check=True,
    )
    return json.loads(completed.stdout)


def review_packet(project: SolarProject, document_id: UUID, payload: bytes) -> PacketReview:
    evidence = []
    values: dict[str, set[Decimal]] = {name: set() for name in LABELS}
    try:
        pages = read_pages(payload)
    except (subprocess.SubprocessError, OSError):
        pages = []
        unavailable = "PDF text could not be extracted within the supported limits."
    else:
        unavailable = "Provide unambiguous module count, module rating (W), and declared DC capacity (kW)."

    inverter_solar = False
    certificate_reference = False
    for page_number, page in enumerate(pages, 1):
        for line in page.splitlines():
            excerpt = line.strip()
            if excerpt.casefold() == "application type: inverter-based solar pv":
                inverter_solar = True
            if re.fullmatch(r"UL 1741 certificate reference: .{1,120}", excerpt, re.IGNORECASE):
                certificate_reference = True
                evidence.append(DocumentEvidence(
                    kind="document", document_id=document_id,
                    page_number=page_number, excerpt=excerpt,
                ))
            for name, pattern in LABELS.items():
                match = pattern.fullmatch(excerpt)
                if match and Decimal(match[1]) > 0:
                    value = Decimal(match[1])
                    if value not in values[name]:
                        values[name].add(value)
                        evidence.append(DocumentEvidence(
                            kind="document", document_id=document_id,
                            page_number=page_number, excerpt=excerpt,
                        ))

    singles = {key: next(iter(found)) if len(found) == 1 else None for key, found in values.items()}
    count, rating, declared = (singles[key] for key in LABELS)
    calculated = count * rating / 1000 if count is not None and rating is not None else None
    if calculated is None or declared is None:
        message = "Conflicting values in the PDF require human review." if any(
            len(found) > 1 for found in values.values()
        ) else unavailable
        dc_check = PacketCheck(kind="dc_capacity", outcome="unknown", message=message)
    elif calculated == declared:
        dc_check = PacketCheck(kind="dc_capacity", outcome="pass",
                               message="Declared DC capacity matches module count × rated watts.")
    else:
        dc_check = PacketCheck(kind="dc_capacity", outcome="fail",
                               message="Declared DC capacity differs from module count × rated watts.")

    checks = [dc_check]
    if (
        project.jurisdiction.casefold() in {"new york", "ny"}
        and (project.utility_name or "").casefold() in {
            "con edison", "consolidated edison", "consolidated edison company of new york"
        }
        and inverter_solar
    ):
        checks.append(PacketCheck(
            kind="ul1741_certificate", outcome="unknown",
            message=(
                "A certificate reference was found. Verify the certificate and its equipment match."
                if certificate_reference else
                "No UL 1741 certificate reference was found in the reviewed PDF. "
                "Check the full packet for a copy of the certificate."
            ),
            source=SourceEvidence(
                kind="source",
                url="https://dps.ny.gov/nys-standardized-interconnection-requirements-effective-october-1-2026",
                retrieved_at=datetime(2026, 12, 8, 16, 30, 36, tzinfo=UTC),
                document_version="NYS SIR, effective October 1, 2026",
                clause="Appendix F, Application Package Checklist — certificate of compliance item",
                page_or_section="Appendix F, printed page 1",
                excerpt="Copy of the certificate of compliance referencing UL 1741.",
            ),
        ))
    checks.append(PacketCheck(
        kind="utility_requirements", outcome="unknown",
        message="The full set of utility requirements has not been assessed.",
    ))

    return PacketReview(
        id=uuid4(), document_id=document_id, project_id=project.id, reviewed_at=datetime.now(UTC),
        facts=ExtractedArrayFacts(
            module_count=int(count) if count is not None else None,
            module_rating_w=format(rating, "f") if rating is not None else None,
            declared_dc_kw=format(declared, "f") if declared is not None else None,
            calculated_dc_kw=format(calculated, "f") if calculated is not None else None,
            evidence=evidence[:30],
        ),
        checks=checks,
    )
