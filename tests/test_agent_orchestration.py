from decimal import Decimal

import pytest

import agent_orchestration
import tender_analysis
import tender_reporting
from product_queries import ProductRecord
from tender_analysis import TenderAnalysisError, TenderAnalysisResult


@pytest.mark.parametrize(
    ("message", "request_type"),
    [
        ("Is TN-LAP-0042 in stock?", "product"),
        ("What is TN_LAP_0042?", "product"),
        ("What is the laptop price?", "product"),
        ("Is an extended support package available?", "company"),
        ("What is the warranty policy?", "company"),
        ("Summarize the main policies from the documents.", "company"),
        ("When can I return an opened item?", "company"),
        ("Check this tender requirement list", "tender"),
        ("Tell me a joke", "unsupported"),
    ],
)
def test_classify_request(message, request_type):
    classified, reason = agent_orchestration.classify_request(message)

    assert classified == request_type
    assert reason


def test_classify_request_rejects_empty_messages():
    with pytest.raises(ValueError, match="must not be empty"):
        agent_orchestration.classify_request("   ")


@pytest.mark.parametrize(
    ("request_type", "expected_route"),
    [
        ("product", "sql_agent"),
        ("company", "rag_agent"),
        ("tender", "tender_agent"),
        ("unsupported", "unsupported_agent"),
    ],
)
def test_supervisor_routes_each_request_type(request_type, expected_route):
    route = agent_orchestration.supervisor_route(
        {"message": "test", "request_type": request_type}
    )

    assert route == expected_route


def test_route_request_rejects_empty_message():
    state = agent_orchestration.route_request("")

    assert state["request_type"] == "unsupported"
    assert state["agent"] == "guardrail"
    assert state["guardrail_blocked"] is True
    assert state["review_status"] == "pending_review"


def test_sql_agent_returns_product_lookup(monkeypatch):
    product = ProductRecord(
        "TN-LAP-0042",
        "TechNest Laptop 42",
        "Laptop",
        Decimal("1250.00"),
        7,
    )

    monkeypatch.setattr(
        "product_queries.get_product_by_code", lambda product_code: product
    )
    monkeypatch.setattr(
        agent_orchestration,
        "_product_answer",
        lambda *args: "TN-LAP-0042 is in stock.",
    )

    state = agent_orchestration.sql_agent({"message": "Is TN-LAP-0042 in stock?"})

    assert state["agent"] == "sql_agent"
    assert state["result"] == product
    assert state["response"] == "TN-LAP-0042 is in stock."


def test_sql_agent_supports_multiple_codes_and_underscore_separators(monkeypatch):
    products = {
        "TN-LAP-0001": ProductRecord(
            "TN-LAP-0001", "Laptop One", "Laptop", Decimal("737.52"), 36
        ),
        "TN-LAP-0004": ProductRecord(
            "TN-LAP-0004", "Laptop Four", "Laptop", Decimal("899.00"), 0
        ),
    }
    looked_up = []
    monkeypatch.setattr(
        "product_queries.get_product_by_code",
        lambda code: looked_up.append(code) or products.get(code),
    )
    captured = {}

    def generate(message, records, missing):
        captured["message"] = message
        captured["records"] = records
        captured["missing"] = missing
        return "TN-LAP-0001 is in stock. TN-LAP-0004 is out of stock."

    monkeypatch.setattr(agent_orchestration, "_product_answer", generate)
    state = agent_orchestration.sql_agent(
        {"message": "Is TN-LAP-0001 and TN_LAP_0004 in stock?"}
    )

    assert looked_up == ["TN-LAP-0001", "TN-LAP-0004"]
    assert [product.product_code for product in captured["records"]] == looked_up
    assert state["response"] == (
        "TN-LAP-0001 is in stock. TN-LAP-0004 is out of stock."
    )
    assert state["result"]["products"] == tuple(products.values())


def test_product_answer_uses_grounded_llm_messages(monkeypatch):
    captured = {}
    product = ProductRecord(
        "TN-LAP-0042", "TechNest Laptop 42", "Laptop", Decimal("1250.00"), 7
    )

    def generate(messages):
        captured["messages"] = messages
        return "TN-LAP-0042 is in stock."

    monkeypatch.setattr("first_llm_call.generate_response", generate)
    answer = agent_orchestration._product_answer(
        "Is TN-LAP-0042 in stock?", (product,), ()
    )

    assert answer == "TN-LAP-0042 is in stock."
    assert (
        "Answer only the facts the customer asks about"
        in captured["messages"][0]["content"]
    )

    assert "TN-LAP-0042" in captured["messages"][1]["content"]
    assert "price 1250.00" in captured["messages"][1]["content"]
    assert "stock quantity 7" in captured["messages"][1]["content"]


def test_product_answer_rejects_contradictory_stock_claim():
    product = ProductRecord(
        "TN-LAP-0001", "Laptop One", "Laptop", Decimal("737.52"), 36
    )

    with pytest.raises(
        agent_orchestration.ProductAnswerValidationError,
        match="says TN-LAP-0001 is out of stock, but the catalog lists 36 units",
    ):
        agent_orchestration._validate_product_answer(
            "Is TN-LAP-0001 in stock?",
            "TN-LAP-0001 is not in stock.",
            (product,),
            (),
        )


def test_product_answer_validates_only_requested_stock_fact():
    product = ProductRecord(
        "TN-LAP-0042", "TechNest Laptop 42", "Laptop", Decimal("1250.00"), 7
    )

    answer = agent_orchestration._validate_product_answer(
        "Is TN-LAP-0042 in stock?",
        "TN-LAP-0042 is in stock.",
        (product,),
        (),
    )

    assert answer == "TN-LAP-0042 is in stock."


def test_product_answer_accepts_single_product_reply_without_repeating_code():
    product = ProductRecord(
        "TN-LAP-0034", "TechNest Laptop 34", "Laptop", Decimal("1099.00"), 12
    )

    answer = agent_orchestration._validate_product_answer(
        "Is TN-LAP-0034 in stock?",
        "Yes, it is currently in stock.",
        (product,),
        (),
    )

    assert answer == "Yes, it is currently in stock."


def test_product_answer_validates_requested_price_without_unasked_fields():
    product = ProductRecord(
        "TN-LAP-0042", "TechNest Laptop 42", "Laptop", Decimal("1250.00"), 7
    )

    answer = agent_orchestration._validate_product_answer(
        "What is the price of TN-LAP-0042?",
        "TN-LAP-0042 costs $1250.00.",
        (product,),
        (),
    )

    assert answer == "TN-LAP-0042 costs $1250.00."


def test_product_answer_reports_which_requested_fact_is_missing():
    product = ProductRecord(
        "TN-LAP-0042", "TechNest Laptop 42", "Laptop", Decimal("1250.00"), 7
    )

    with pytest.raises(
        agent_orchestration.ProductAnswerValidationError,
        match="omitted the catalog price for TN-LAP-0042",
    ):
        agent_orchestration._validate_product_answer(
            "What is the price of TN-LAP-0042?",
            "TN-LAP-0042 is a laptop.",
            (product,),
            (),
        )


def test_product_answer_validates_each_products_stock_claim_separately():
    available = ProductRecord(
        "TN-LAP-0001", "Laptop One", "Laptop", Decimal("737.52"), 36
    )
    unavailable = ProductRecord(
        "TN-LAP-0004", "Laptop Four", "Laptop", Decimal("899.00"), 0
    )
    answer = "TN-LAP-0001 is in stock. TN-LAP-0004 is out of stock."

    assert (
        agent_orchestration._validate_product_answer(
            "Are TN-LAP-0001 and TN-LAP-0004 in stock?",
            answer,
            (available, unavailable),
            (),
        )
        == answer
    )


def test_product_answer_accepts_quantity_only_for_how_many_question():
    product = ProductRecord(
        "TN-LAP-0042", "TechNest Laptop 42", "Laptop", Decimal("1250.00"), 7
    )

    answer = agent_orchestration._validate_product_answer(
        "How many units of TN-LAP-0042 are in stock?",
        "There are 7 units for TN-LAP-0042.",
        (product,),
        (),
    )

    assert answer == "There are 7 units for TN-LAP-0042."


def test_product_answer_requires_exact_quantity_when_customer_asks():
    product = ProductRecord(
        "TN-LAP-0042", "TechNest Laptop 42", "Laptop", Decimal("1250.00"), 7
    )

    with pytest.raises(
        agent_orchestration.ProductAnswerValidationError,
        match="omitted the catalog stock quantity",
    ):
        agent_orchestration._validate_product_answer(
            "How many units of TN-LAP-0042 are in stock?",
            "TN-LAP-0042 is in stock.",
            (product,),
            (),
        )


def test_product_answer_does_not_allow_invented_specifications():
    product = ProductRecord(
        "TN-LAP-0042", "TechNest Laptop 42", "Laptop", Decimal("1250.00"), 7
    )

    with pytest.raises(
        agent_orchestration.ProductAnswerValidationError,
        match="catalog has no specifications",
    ):
        agent_orchestration._validate_product_answer(
            "What are the specifications of TN-LAP-0042?",
            "TN-LAP-0042 has 32GB RAM and a 4K display.",
            (product,),
            (),
        )


def test_sql_agent_surfaces_llm_failure_and_uses_verified_fallback(monkeypatch):
    product = ProductRecord(
        "TN-LAP-0042", "TechNest Laptop 42", "Laptop", Decimal("1250.00"), 7
    )
    monkeypatch.setattr("product_queries.get_product_by_code", lambda code: product)

    def fail_generation(*args):
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr(agent_orchestration, "_product_answer", fail_generation)
    monkeypatch.setattr("first_llm_call.get_last_provider", lambda: "groq")
    state = agent_orchestration.sql_agent({"message": "Is TN-LAP-0042 in stock?"})

    assert state["llm_provider"] == "groq"
    assert state["llm_error"] == "RuntimeError"
    assert state["llm_error_details"] == "provider unavailable"
    assert "1250.00" in state["response"]
    assert "category is Laptop" in state["response"]
    assert "stock quantity is 7" in state["response"]
    assert "it is in stock" in state["response"]


def test_product_fallback_reports_category_and_unavailable_stock():
    product = ProductRecord(
        "TN-MON-0040", "TechView Display", "Monitor", Decimal("1387.43"), 0
    )

    answer = agent_orchestration._product_fallback((product,), ())

    assert "category is Monitor" in answer
    assert "stock quantity is 0" in answer
    assert "it is out of stock" in answer


def test_sql_agent_requires_a_product_code():
    state = agent_orchestration.sql_agent({"message": "What laptops are available?"})

    assert state["agent"] == "sql_agent"
    assert "product code" in state["response"]


def test_sql_agent_handles_database_failure(monkeypatch):
    import psycopg2

    def fail_lookup(product_code):
        raise psycopg2.OperationalError("database unavailable")

    monkeypatch.setattr("product_queries.get_product_by_code", fail_lookup)

    state = agent_orchestration.sql_agent({"message": "Is TN-LAP-0042 in stock?"})

    assert state["agent"] == "sql_agent"
    assert state["result"] is None
    assert "database is unavailable" in state["response"]


def test_rag_agent_calls_grounded_answer(monkeypatch):
    import policy_rag

    monkeypatch.setattr(policy_rag, "_build_rag", lambda: object())
    monkeypatch.setattr(
        policy_rag,
        "answer_question",
        lambda rag, message: "Use the warranty policy. [warranty_policy.docx]",
    )

    state = agent_orchestration.rag_agent({"message": "What is the warranty policy?"})

    assert state["agent"] == "rag_agent"
    assert state["response"] == "Use the warranty policy. [warranty_policy.docx]"


def test_tender_agent_reports_missing_tender_number():
    state = agent_orchestration.tender_agent(
        {"message": "Please review this tender requirement list"}
    )

    assert state["agent"] == "tender_agent"
    assert "tender number" in state["response"]
    assert state["result"] is None
    assert state["review_status"] == "pending_review"


def _sample_analysis_result():
    return TenderAnalysisResult(
        requirement_number=1,
        requirement_text="TN-LAP-0001 must be ISO-certified and stock-ready.",
        product_code="TN-LAP-0001",
        status="Yes",
        evidence=("ISO-9001 certificate listed.", "Stock quantity 3."),
        sources=("tender_1.pdf, page 1", "PostgreSQL products (read-only lookup)"),
    )


@pytest.mark.parametrize(
    "message",
    [
        "Check tender_1 requirements",
        "Check tender1 requirements",
        "Review tender number 1 requirements",
        "Check tender #1 requirements",
    ],
)
def test_tender_agent_accepts_supported_number_formats(monkeypatch, tmp_path, message):
    monkeypatch.setattr(
        tender_analysis, "analyze_tender", lambda path: (_sample_analysis_result(),)
    )
    monkeypatch.setattr(tender_reporting, "REPORT_DIRECTORY", tmp_path)

    state = agent_orchestration.tender_agent({"message": message})

    assert state["agent"] == "tender_agent"
    assert "1 requirements" in state["response"]
    assert state["result"]["source"] == "tender_analysis"
    assert state["result"]["requirements"][0]["requirement_text"].startswith("TN-LAP")
    assert state["review_status"] == "pending_review"
    assert (tmp_path / "tender_1_analysis.xlsx").is_file()


def test_tender_agent_rejects_numbers_outside_supported_range():
    state = agent_orchestration.tender_agent(
        {"message": "Prepare a report for tender 4"}
    )

    assert state["agent"] == "tender_agent"
    assert "outside tender numbers 1 to 3" in state["response"]
    assert state["result"] is None
    assert state["review_status"] == "pending_review"


def test_tender_agent_falls_back_to_answer_key_when_analysis_unavailable(
    monkeypatch, tmp_path
):
    import pandas as pd

    answer_key = pd.DataFrame(
        [
            {
                "tender_file": "tender_1.pdf",
                "requirement_number": 1,
                "product_code": "TN-LAP-0001",
                "expected_result": "Yes",
                "evidence": "ISO; stock 3",
            },
            {
                "tender_file": "tender_1.pdf",
                "requirement_number": 2,
                "product_code": "TN-MON-0002",
                "expected_result": "No",
                "evidence": "No ISO; stock 0",
            },
        ]
    )

    def fail_analysis(path):
        raise TenderAnalysisError("PostgreSQL is unavailable.")

    monkeypatch.setattr(tender_analysis, "analyze_tender", fail_analysis)
    monkeypatch.setattr(pd, "read_excel", lambda path: answer_key)
    monkeypatch.setattr(
        agent_orchestration,
        "_fallback_requirement_texts",
        lambda path: {1: "Requirement one text", 2: "Requirement two text"},
    )
    monkeypatch.setattr(tender_reporting, "REPORT_DIRECTORY", tmp_path)

    state = agent_orchestration.tender_agent({"message": "Check tender 1 requirements"})

    result = state["result"]
    assert result["source"] == "answer_key_fallback"
    assert result["requirements"][0]["requirement_text"] == "Requirement one text"
    assert result["requirements"][0]["status"] == "Yes"
    assert result["requirements"][0]["result_source"] == "answer_key_fallback"
    assert result["summary"] == {"Yes": 1, "Partly": 0, "No": 1}
    assert result["review_status"] == "pending_review"
    assert "answer_key_fallback" in state["response"]
    assert (tmp_path / "tender_1_analysis.xlsx").is_file()


def test_tender_agent_reports_error_when_analysis_and_fallback_are_unavailable(
    monkeypatch,
):
    import pandas as pd

    monkeypatch.setattr(
        tender_analysis,
        "analyze_tender",
        lambda path: (_ for _ in ()).throw(TenderAnalysisError("source unavailable")),
    )
    monkeypatch.setattr(
        pd,
        "read_excel",
        lambda path: (_ for _ in ()).throw(FileNotFoundError(path)),
    )

    state = agent_orchestration.tender_agent({"message": "Check tender 2 requirements"})

    assert state["result"]["source"] == "unavailable"
    assert state["result"]["fallback_error"] == "FileNotFoundError"
    assert "no report was prepared" in state["response"]
    assert state["review_status"] == "pending_review"


def test_tender_agent_handles_malformed_answer_key_rows(monkeypatch):
    import pandas as pd

    answer_key = pd.DataFrame(
        [
            {
                "tender_file": "tender_1.pdf",
                "requirement_number": "not-a-number",
                "product_code": "TN-LAP-0001",
                "expected_result": "Yes",
                "evidence": "ISO certificate",
            }
        ]
    )
    monkeypatch.setattr(
        tender_analysis,
        "analyze_tender",
        lambda path: (_ for _ in ()).throw(TenderAnalysisError("source unavailable")),
    )
    monkeypatch.setattr(pd, "read_excel", lambda path: answer_key)
    monkeypatch.setattr(
        agent_orchestration, "_fallback_requirement_texts", lambda path: {}
    )

    state = agent_orchestration.tender_agent(
        {"message": "Review tender 1 requirements"}
    )

    assert state["result"]["source"] == "unavailable"
    assert state["result"]["fallback_error"] == "ValueError"
    assert "invalid requirement data" in state["response"]
    assert state["review_status"] == "pending_review"


def test_tender_agent_preserves_results_when_report_write_fails(monkeypatch):
    from tender_reporting import TenderReportError

    monkeypatch.setattr(
        tender_analysis, "analyze_tender", lambda path: (_sample_analysis_result(),)
    )

    def fail_report(*args, **kwargs):
        raise TenderReportError("output directory is not writable")

    monkeypatch.setattr(tender_reporting, "write_tender_report", fail_report)

    state = agent_orchestration.tender_agent(
        {"message": "Review tender 1 requirements"}
    )

    assert state["result"]["source"] == "tender_analysis"
    assert state["result"]["requirements"][0]["product_code"] == "TN-LAP-0001"
    assert "report_error" in state["result"]
    assert "could not be written" in state["response"]
    assert state["review_status"] == "pending_review"


def test_reply_and_human_review_agents_prepare_pending_draft():
    draft_state = agent_orchestration.reply_agent(
        {"response": "The warranty is 24 months. [warranty_policy.docx]"}
    )
    review_state = agent_orchestration.human_review_agent(draft_state)

    assert (
        draft_state["draft_response"]
        == "The warranty is 24 months. [warranty_policy.docx]"
    )
    assert review_state["review_required"] is True
    assert review_state["review_status"] == "pending_review"


def test_route_request_returns_tender_analysis_pending_review(monkeypatch, tmp_path):
    monkeypatch.setattr(
        tender_analysis, "analyze_tender", lambda path: (_sample_analysis_result(),)
    )
    monkeypatch.setattr(tender_reporting, "REPORT_DIRECTORY", tmp_path)

    state = agent_orchestration.route_request("Review tender 1 requirements")

    assert state["request_type"] == "tender"
    assert state["agent"] == "tender_agent"
    assert state["result"]["source"] == "tender_analysis"
    assert state["result"]["requirements"][0]["requirement_number"] == 1
    assert state["review_required"] is True
    assert state["review_status"] == "pending_review"
    assert state["draft_response"] == state["response"]


def test_route_request_finishes_trace_and_reraises_unexpected_failure(monkeypatch):
    finished = []

    class FakeTrace:
        def __init__(self, message):
            pass

        def finish(self, state):
            finished.append(state)

    def fail_build():
        raise RuntimeError("workflow failed")

    monkeypatch.setattr(agent_orchestration, "RequestTrace", FakeTrace)
    monkeypatch.setattr(agent_orchestration, "build_workflow", fail_build)

    with pytest.raises(RuntimeError, match="workflow failed"):
        agent_orchestration.route_request("What is the warranty policy?")

    assert finished[0]["agent"] == "workflow_error"
    assert finished[0]["response"] == "RuntimeError"


def test_route_request_preserves_llm_provider_when_draft_falls_back(monkeypatch):
    product = ProductRecord(
        "TN-LAP-0042", "TechNest Laptop 42", "Laptop", Decimal("1250.00"), 7
    )
    monkeypatch.setattr("product_queries.get_product_by_code", lambda code: product)
    monkeypatch.setattr(
        agent_orchestration,
        "_product_answer",
        lambda *args: (_ for _ in ()).throw(
            agent_orchestration.ProductAnswerValidationError("draft rejected")
        ),
    )
    monkeypatch.setattr("first_llm_call.get_last_provider", lambda: "groq")

    state = agent_orchestration.route_request("Is TN-LAP-0042 in stock?")

    assert state["llm_provider"] == "groq"
    assert state["llm_error"] == "ProductAnswerValidationError"
    assert state["review_status"] == "pending_review"


def test_route_request_returns_selected_agent(monkeypatch):
    monkeypatch.setattr(
        "product_queries.get_product_by_code",
        lambda product_code: None,
    )

    state = agent_orchestration.route_request("Is TN-LAP-0042 in stock?")

    assert state["request_type"] == "product"
    assert state["agent"] == "sql_agent"
    assert state["response"] == "No product was found for TN-LAP-0042."
    assert state["draft_response"] == state["response"]
    assert state["review_required"] is True
    assert state["review_status"] == "pending_review"
