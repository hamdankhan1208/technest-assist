"""Source-grounded extraction and analysis of tender requirements."""

import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal

import pandas as pd
import psycopg2
from openpyxl.utils.exceptions import InvalidFileException
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from product_queries import ProductRecord, get_product_by_code

TenderStatus = Literal["Yes", "Partly", "No"]
PRODUCT_CODE_PATTERN = re.compile(r"TN-(?:LAP|MON|OFF)-\d{4}", re.IGNORECASE)
_REQUIREMENT_START = re.compile(
    r"^\s*[-\u2022]?\s*Requirement\s+(\d+)\s*:\s*(.*?)\s*$", re.IGNORECASE
)


class TenderAnalysisError(RuntimeError):
    """A tender source could not be safely read or verified."""


@dataclass(frozen=True)
class TenderRequirement:
    requirement_number: int
    requirement_text: str
    product_code: str | None
    source_file: str
    page_number: int


@dataclass(frozen=True)
class TenderAnalysisResult:
    requirement_number: int
    requirement_text: str
    product_code: str | None
    status: TenderStatus | None
    evidence: tuple[str, ...]
    sources: tuple[str, ...]
    issue: str | None = None


@dataclass(frozen=True)
class _CertificateEvidence:
    iso_certificate: str | None
    ce_certified: bool | None
    iso_issue: str | None = None
    ce_issue: str | None = None


def _build_requirement(
    number: int, lines: list[str], source_file: str, page_number: int
) -> TenderRequirement:
    text = " ".join(part.strip() for part in lines if part.strip())
    match = PRODUCT_CODE_PATTERN.search(text)
    code = match.group(0).upper() if match else None
    return TenderRequirement(number, text, code, source_file, page_number)


def extract_tender_requirements(pdf_path: str | Path) -> tuple[TenderRequirement, ...]:
    """Extract numbered requirement text and product codes from a tender PDF."""

    path = Path(pdf_path)
    if not path.is_file():
        raise TenderAnalysisError("Tender PDF is missing.")

    try:
        reader = PdfReader(str(path), strict=True)
        requirements: list[TenderRequirement] = []
        current_number: int | None = None
        current_lines: list[str] = []
        current_page = 0

        def finish_requirement() -> None:
            if current_number is not None:
                requirements.append(
                    _build_requirement(
                        current_number, current_lines, path.name, current_page
                    )
                )

        for page_number, page in enumerate(reader.pages, start=1):
            page_text = page.extract_text()
            if not isinstance(page_text, str):
                continue
            for line in page_text.splitlines():
                start = _REQUIREMENT_START.match(line)
                if start:
                    finish_requirement()
                    current_number = int(start.group(1))
                    current_lines = [start.group(2)]
                    current_page = page_number
                elif current_number is not None and line.strip():
                    current_lines.append(line.strip())

        finish_requirement()
    except (OSError, PdfReadError, ValueError, TypeError) as error:
        raise TenderAnalysisError("Tender PDF could not be read safely.") from error

    if not requirements:
        raise TenderAnalysisError("Tender PDF contains no numbered requirements.")
    numbers = [item.requirement_number for item in requirements]
    if len(numbers) != len(set(numbers)):
        raise TenderAnalysisError("Tender PDF contains duplicate requirement numbers.")
    return tuple(requirements)


def _certificate_value(value: object, accepted: set[str]) -> bool | None:
    if value is None or pd.isna(value):
        return None
    if not isinstance(value, str):
        return None
    normalized = value.strip().casefold()
    if normalized in accepted:
        return True
    if normalized in {"no", "false", "0"}:
        return False
    return None


def _load_certificates(
    certificates_path: str | Path,
) -> dict[str, _CertificateEvidence]:
    path = Path(certificates_path)
    if not path.is_file():
        raise TenderAnalysisError("Certificate workbook is missing.")
    try:
        frame = pd.read_excel(path)
    except (
        OSError,
        ValueError,
        ImportError,
        zipfile.BadZipFile,
        InvalidFileException,
    ) as error:
        raise TenderAnalysisError(
            "Certificate workbook could not be read safely."
        ) from error

    required = {"product_code", "iso_cert", "ce_certified"}
    if not required.issubset(frame.columns):
        raise TenderAnalysisError("Certificate workbook has an invalid schema.")

    certificates: dict[str, _CertificateEvidence] = {}
    duplicates: set[str] = set()
    for row in frame.loc[:, ["product_code", "iso_cert", "ce_certified"]].itertuples(
        index=False, name=None
    ):
        raw_code, raw_iso, raw_ce = row
        if not isinstance(raw_code, str):
            continue
        code = raw_code.strip().upper()
        if not PRODUCT_CODE_PATTERN.fullmatch(code):
            continue
        if code in certificates:
            duplicates.add(code)
            continue

        iso_certificate = None
        iso_issue = None
        if raw_iso is not None and not pd.isna(raw_iso):
            if isinstance(raw_iso, str) and raw_iso.strip():
                iso_certificate = raw_iso.strip()
            else:
                iso_issue = "Certificate workbook has an invalid ISO certificate value."

        ce_certified = _certificate_value(raw_ce, {"yes", "true", "1"})
        ce_issue = None
        if raw_ce is not None and not pd.isna(raw_ce) and ce_certified is None:
            ce_issue = "Certificate workbook has an invalid CE certification value."

        certificates[code] = _CertificateEvidence(
            iso_certificate, ce_certified, iso_issue, ce_issue
        )

    if duplicates:
        duplicate_codes = ", ".join(sorted(duplicates))
        raise TenderAnalysisError(
            f"Certificate workbook has duplicate product codes: {duplicate_codes}."
        )
    return certificates


def _required_checks(requirement_text: str) -> tuple[str, ...]:
    checks = []
    if re.search(r"\bISO\b", requirement_text, re.IGNORECASE):
        checks.append("ISO")
    if re.search(r"\bCE\b", requirement_text, re.IGNORECASE):
        checks.append("CE")
    if re.search(
        r"\b(?:stock[- ]ready|in stock|available)\b", requirement_text, re.IGNORECASE
    ):
        checks.append("stock")
    return tuple(checks)


def _classify(checks: tuple[bool, ...]) -> TenderStatus:
    passed = sum(checks)
    if passed == len(checks):
        return "Yes"
    if passed == 0:
        return "No"
    return "Partly"


def analyze_tender(
    pdf_path: str | Path,
    *,
    certificates_path: str | Path | None = None,
    product_lookup: Callable[[str], ProductRecord | None] = get_product_by_code,
) -> tuple[TenderAnalysisResult, ...]:
    """Analyze requirements against read-only PostgreSQL and certificate evidence.

    A missing or unreadable source, or a PostgreSQL error, raises a bounded
    ``TenderAnalysisError`` rather than returning unsupported Yes/No conclusions.
    """

    path = Path(pdf_path)
    requirements = extract_tender_requirements(path)
    certificate_file = (
        Path(certificates_path)
        if certificates_path is not None
        else Path(__file__).resolve().parent / "data" / "certificates.xlsx"
    )
    certificates = _load_certificates(certificate_file)
    results = []

    for requirement in requirements:
        sources = [f"{requirement.source_file}, page {requirement.page_number}"]
        evidence: list[str] = []
        if requirement.product_code is None:
            results.append(
                TenderAnalysisResult(
                    requirement.requirement_number,
                    requirement.requirement_text,
                    None,
                    None,
                    (
                        "No supported TechNest product code was found in the requirement.",
                    ),
                    tuple(sources),
                    "Requirement cannot be matched without a product code.",
                )
            )
            continue

        try:
            product = product_lookup(requirement.product_code)
        except psycopg2.Error as error:
            raise TenderAnalysisError(
                "PostgreSQL is unavailable; tender analysis was not completed."
            ) from error

        sources.append("PostgreSQL products (read-only lookup)")
        sources.append(certificate_file.name)
        if product is None:
            evidence.append(
                f"Product code {requirement.product_code} is not present in the PostgreSQL catalog."
            )
            results.append(
                TenderAnalysisResult(
                    requirement.requirement_number,
                    requirement.requirement_text,
                    requirement.product_code,
                    "No",
                    tuple(evidence),
                    tuple(sources),
                )
            )
            continue

        if (
            not isinstance(product, ProductRecord)
            or not isinstance(product.product_code, str)
            or product.product_code.upper() != requirement.product_code
        ):
            results.append(
                TenderAnalysisResult(
                    requirement.requirement_number,
                    requirement.requirement_text,
                    requirement.product_code,
                    None,
                    ("PostgreSQL returned an invalid product record.",),
                    tuple(sources),
                    "Product lookup returned unexpected data.",
                )
            )
            continue
        if (
            isinstance(product.stock_quantity, bool)
            or not isinstance(product.stock_quantity, int)
            or product.stock_quantity < 0
        ):
            results.append(
                TenderAnalysisResult(
                    requirement.requirement_number,
                    requirement.requirement_text,
                    requirement.product_code,
                    None,
                    ("PostgreSQL returned an invalid stock quantity.",),
                    tuple(sources),
                    "Product lookup returned unexpected stock data.",
                )
            )
            continue

        certificate = certificates.get(requirement.product_code)
        checks = _required_checks(requirement.requirement_text)
        check_results: list[bool] = []
        issue = None
        for check in checks:
            if check == "ISO":
                if certificate is not None and certificate.iso_issue:
                    issue = certificate.iso_issue
                    break
                value = (
                    certificate is not None and certificate.iso_certificate is not None
                )
                evidence.append(
                    f"ISO certificate {certificate.iso_certificate} is listed in {certificate_file.name}."
                    if value and certificate is not None
                    else f"No ISO certificate is listed in {certificate_file.name}."
                )
            elif check == "CE":
                if certificate is not None and certificate.ce_issue:
                    issue = certificate.ce_issue
                    break
                value = certificate is not None and certificate.ce_certified is True
                evidence.append(
                    f"CE certification is listed in {certificate_file.name}."
                    if value
                    else f"No CE certification is listed in {certificate_file.name}."
                )
            else:
                value = product.stock_quantity > 0
                evidence.append(
                    f"PostgreSQL reports stock quantity {product.stock_quantity}."
                )
            check_results.append(value)

        if not checks:
            issue = "Requirement does not contain a supported certification or stock condition."
        if issue:
            results.append(
                TenderAnalysisResult(
                    requirement.requirement_number,
                    requirement.requirement_text,
                    requirement.product_code,
                    None,
                    tuple(evidence) or (issue,),
                    tuple(sources),
                    issue,
                )
            )
        else:
            results.append(
                TenderAnalysisResult(
                    requirement.requirement_number,
                    requirement.requirement_text,
                    requirement.product_code,
                    _classify(tuple(check_results)),
                    tuple(evidence),
                    tuple(sources),
                )
            )

    return tuple(results)
