from decimal import Decimal
from pathlib import Path

import pandas as pd
import psycopg2
import pytest
from fpdf import FPDF

from product_queries import ProductRecord
from tender_analysis import (
    TenderAnalysisError,
    analyze_tender,
    extract_tender_requirements,
)


@pytest.fixture
def tender_sources(tmp_path):
    pdf_path = tmp_path / "sample.pdf"
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    pdf.multi_cell(
        180,
        8,
        text=(
            "Requirement 1: TN-LAP-0001 must be ISO-certified and stock-ready.\n"
            "Requirement 2: TN-MON-0002 must be ISO-certified and stock-ready.\n"
            "Requirement 3: TN-OFF-0003 must be ISO-certified and stock-ready."
        ),
    )
    pdf.output(str(pdf_path))

    certificates_path = tmp_path / "certificates.xlsx"
    pd.DataFrame(
        [
            {
                "product_code": "TN-LAP-0001",
                "iso_cert": "ISO-9001-12345",
                "ce_certified": "Yes",
            },
            {"product_code": "TN-MON-0002", "iso_cert": None, "ce_certified": "No"},
            {"product_code": "TN-OFF-0003", "iso_cert": None, "ce_certified": "Yes"},
        ]
    ).to_excel(certificates_path, index=False)
    return pdf_path, certificates_path


def _product(product_code, stock_quantity):
    return ProductRecord(
        product_code,
        "Test product",
        "Laptop",
        Decimal("100.00"),
        stock_quantity,
    )


def test_extracts_requirement_numbers_text_codes_and_pdf_sources(tender_sources):
    pdf_path, _ = tender_sources

    requirements = extract_tender_requirements(pdf_path)

    assert len(requirements) == 3
    assert requirements[0].requirement_number == 1
    assert requirements[0].product_code == "TN-LAP-0001"
    assert "ISO-certified and stock-ready" in requirements[0].requirement_text
    assert requirements[0].source_file == "sample.pdf"
    assert requirements[0].page_number == 1


def test_analyze_tender_classifies_yes_partly_and_no_with_evidence_and_sources(
    tender_sources,
):
    pdf_path, certificates_path = tender_sources
    stock = {"TN-LAP-0001": 5, "TN-MON-0002": 5, "TN-OFF-0003": 0}

    results = analyze_tender(
        pdf_path,
        certificates_path=certificates_path,
        product_lookup=lambda code: _product(code, stock[code]),
    )

    assert [result.status for result in results] == ["Yes", "Partly", "No"]
    for result in results:
        assert result.product_code
        assert result.evidence
        assert any("sample.pdf, page 1" in source for source in result.sources)
        assert "PostgreSQL products (read-only lookup)" in result.sources
        assert "certificates.xlsx" in result.sources
    assert "ISO-9001-12345" in results[0].evidence[0]
    assert "stock quantity 5" in results[0].evidence[1]
    assert results[1].status == "Partly"
    assert "No ISO certificate" in results[1].evidence[0]
    assert results[2].status == "No"
    assert "No ISO certificate" in results[2].evidence[0]
    assert "stock quantity 0" in results[2].evidence[1]


def test_unknown_product_is_classified_no_with_catalog_evidence(tender_sources):
    pdf_path, certificates_path = tender_sources

    result = analyze_tender(
        pdf_path,
        certificates_path=certificates_path,
        product_lookup=lambda code: None,
    )[0]

    assert result.status == "No"
    assert "not present in the PostgreSQL catalog" in result.evidence[0]


def test_requirement_without_product_code_is_unverified(tender_sources, tmp_path):
    pdf_path, certificates_path = tender_sources
    unmatchable = tmp_path / "no_code.pdf"
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    pdf.cell(180, 10, text="Requirement 1: Must be ISO-certified and stock-ready.")
    pdf.output(str(unmatchable))
    lookup_calls = []

    result = analyze_tender(
        unmatchable,
        certificates_path=certificates_path,
        product_lookup=lambda code: lookup_calls.append(code),
    )[0]

    assert result.product_code is None
    assert result.status is None
    assert result.issue
    assert lookup_calls == []
    assert result.sources == ("no_code.pdf, page 1",)


def test_missing_pdf_and_malformed_pdf_are_reported_safely(tmp_path):
    with pytest.raises(TenderAnalysisError, match="Tender PDF is missing"):
        extract_tender_requirements(tmp_path / "missing.pdf")

    malformed = tmp_path / "malformed.pdf"
    malformed.write_bytes(b"not a PDF")
    with pytest.raises(TenderAnalysisError, match="could not be read safely"):
        extract_tender_requirements(malformed)


def test_pdf_without_requirements_is_rejected(tender_sources, tmp_path):
    no_requirements = tmp_path / "empty_tender.pdf"
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    pdf.cell(180, 10, text="This tender has no numbered clauses.")
    pdf.output(str(no_requirements))

    with pytest.raises(TenderAnalysisError, match="no numbered requirements"):
        extract_tender_requirements(no_requirements)


def test_missing_or_malformed_certificate_workbook_is_reported(
    tender_sources, tmp_path
):
    pdf_path, _ = tender_sources
    with pytest.raises(TenderAnalysisError, match="Certificate workbook is missing"):
        analyze_tender(pdf_path, certificates_path=tmp_path / "missing.xlsx")

    malformed = tmp_path / "malformed.xlsx"
    malformed.write_bytes(b"not an Excel workbook")
    with pytest.raises(TenderAnalysisError, match="could not be read safely"):
        analyze_tender(pdf_path, certificates_path=malformed)


def test_invalid_certificate_schema_is_reported(tender_sources, tmp_path):
    pdf_path, _ = tender_sources
    invalid = tmp_path / "invalid.xlsx"
    pd.DataFrame([{"product_code": "TN-LAP-0001"}]).to_excel(invalid, index=False)

    with pytest.raises(TenderAnalysisError, match="invalid schema"):
        analyze_tender(pdf_path, certificates_path=invalid)


def test_database_outage_is_reported_without_claiming_a_status(tender_sources):
    pdf_path, certificates_path = tender_sources

    def unavailable(code):
        raise psycopg2.OperationalError("connection refused")

    with pytest.raises(TenderAnalysisError, match="PostgreSQL is unavailable"):
        analyze_tender(
            pdf_path,
            certificates_path=certificates_path,
            product_lookup=unavailable,
        )


def test_unexpected_product_data_is_unverified(tender_sources):
    pdf_path, certificates_path = tender_sources

    result = analyze_tender(
        pdf_path,
        certificates_path=certificates_path,
        product_lookup=lambda code: {"product_code": code, "stock_quantity": 5},
    )[0]

    assert result.status is None
    assert result.issue == "Product lookup returned unexpected data."
    assert "PostgreSQL returned an invalid product record." in result.evidence


def test_sample_tender_pdfs_extract_all_numbered_requirements():
    data_dir = Path(__file__).resolve().parents[1] / "data" / "tenders"
    expected_counts = {"tender_1.pdf": 20, "tender_2.pdf": 18, "tender_3.pdf": 16}

    for filename, expected_count in expected_counts.items():
        requirements = extract_tender_requirements(data_dir / filename)
        assert len(requirements) == expected_count
        assert all(requirement.product_code for requirement in requirements)
        assert [item.requirement_number for item in requirements] == list(
            range(1, expected_count + 1)
        )
