from openpyxl import Workbook, load_workbook
import pytest

from tender_reporting import TenderReportError, write_tender_report


@pytest.fixture
def report_requirements():
    return [
        {
            "requirement_number": 3,
            "requirement_text": "Must be ISO-certified and stock-ready.",
            "product_code": "TN-OFF-0003",
            "status": None,
            "evidence": ["Evidence unavailable."],
            "sources": ["tender_1.pdf, page 1"],
            "result_source": "tender_analysis",
        },
        {
            "requirement_number": 1,
            "requirement_text": "Must carry ISO certification.",
            "product_code": "TN-LAP-0001",
            "status": "Yes",
            "evidence": ["ISO-9001 certificate listed."],
            "sources": ["tender_1.pdf, page 1", "certificates.xlsx"],
            "result_source": "tender_analysis",
        },
        {
            "requirement_number": 2,
            "requirement_text": "Must be CE-certified and in stock.",
            "product_code": "TN-MON-0002",
            "status": "Partly",
            "evidence": ["No CE certification.", "Stock quantity 4."],
            "sources": ["tender_1.pdf, page 1", "PostgreSQL products"],
            "result_source": "tender_analysis",
        },
        {
            "requirement_number": 4,
            "requirement_text": "Must have a valid product match.",
            "product_code": "TN-LAP-0004",
            "status": "No",
            "evidence": ["Product was not found."],
            "sources": ["tender_1.pdf, page 2", "PostgreSQL products"],
            "result_source": "tender_analysis",
        },
    ]


def _workbook_values(path):
    workbook = load_workbook(path, data_only=True)
    try:
        return {
            sheet.title: [list(row) for row in sheet.iter_rows(values_only=True)]
            for sheet in workbook.worksheets
        }
    finally:
        workbook.close()


def test_report_has_requirement_rows_and_summary_counts(tmp_path, report_requirements):
    path = write_tender_report(
        1,
        "tender_1.pdf",
        "tender_analysis",
        report_requirements,
        output_directory=tmp_path,
    )

    workbook = load_workbook(path, data_only=True)
    try:
        requirements = workbook["Requirements"]
        assert requirements.max_row == 5
        assert [requirements.cell(row, 1).value for row in range(2, 6)] == [1, 2, 3, 4]
        assert requirements.cell(2, 2).value == "Must carry ISO certification."
        assert requirements.cell(2, 3).value == "TN-LAP-0001"
        assert requirements.cell(2, 4).value == "Yes"
        assert requirements.cell(2, 5).value == "ISO-9001 certificate listed."
        assert requirements.cell(2, 6).value == "tender_analysis"
        assert "certificates.xlsx" in requirements.cell(2, 7).value
        assert requirements.cell(4, 4).value == "Unverified"

        summary = workbook["Summary"]
        assert summary["B2"].value == 1
        assert summary["B3"].value == "tender_1.pdf"
        assert summary["B4"].value == "tender_analysis"
        assert summary["B5"].value == "pending_review"
        assert summary["B6"].value == 4
        assert summary["B7"].value == 1
        assert summary["B8"].value == 1
        assert summary["B9"].value == 1
    finally:
        workbook.close()


def test_report_generation_is_repeatable(tmp_path, report_requirements):
    first_path = write_tender_report(
        1,
        "tender_1.pdf",
        "tender_analysis",
        report_requirements,
        output_directory=tmp_path,
    )
    first_values = _workbook_values(first_path)
    first_bytes = first_path.read_bytes()
    second_path = write_tender_report(
        1,
        "tender_1.pdf",
        "tender_analysis",
        report_requirements,
        output_directory=tmp_path,
    )

    assert second_path == first_path
    assert second_path.read_bytes() == first_bytes
    assert _workbook_values(second_path) == first_values


def test_report_refuses_to_overwrite_unrelated_file(tmp_path, report_requirements):
    target = tmp_path / "tender_1_analysis.xlsx"
    workbook = Workbook()
    workbook.active["A1"] = "Unrelated user data"
    workbook.save(target)

    with pytest.raises(TenderReportError, match="unrelated file"):
        write_tender_report(
            1,
            "tender_1.pdf",
            "tender_analysis",
            report_requirements,
            output_directory=tmp_path,
        )

    saved = load_workbook(target, data_only=True)
    try:
        assert saved.active["A1"].value == "Unrelated user data"
    finally:
        saved.close()
