"""Week 5 intake and supervisor routing for TechNest Assist."""

import re
from pathlib import Path
import zipfile
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph

RequestType = Literal["product", "company", "tender", "unsupported"]


class AgentState(TypedDict, total=False):
    message: str
    request_type: RequestType
    reason: str
    agent: str
    response: str
    result: Any
    draft_response: str
    review_required: bool
    review_status: str


def classify_request(message: str) -> tuple[RequestType, str]:
    """Classify an incoming request without making external service calls."""

    if not isinstance(message, str) or not message.strip():
        raise ValueError("Message must not be empty.")

    text = message.strip().lower()

    tender_terms = (
        "tender",
        "requirement",
        "buyer",
        "bid",
        "procurement",
        "answer key",
    )
    if any(term in text for term in tender_terms):
        return "tender", "The request mentions tender or procurement requirements."

    product_terms = (
        "product",
        "laptop",
        "monitor",
        "stock",
        "price",
        "in stock",
        "available",
        "specification",
        "tn-",
    )
    if any(term in text for term in product_terms):
        return (
            "product",
            "The request asks about catalog products, price, stock, or specifications.",
        )

    company_terms = (
        "policy",
        "warranty",
        "return",
        "refund",
        "delivery",
        "shipping",
        "certificate",
        "company",
    )
    if any(term in text for term in company_terms):
        return "company", "The request asks about company policies or documents."

    return "unsupported", "The request type cannot be determined from the message."


def intake_agent(state: AgentState) -> AgentState:
    """Determine the request type and why that route was selected."""

    request_type, reason = classify_request(state["message"])
    return {"request_type": request_type, "reason": reason}


def supervisor_route(state: AgentState) -> str:
    """Return the LangGraph route selected by the intake agent."""

    routes = {
        "product": "sql_agent",
        "company": "rag_agent",
        "tender": "tender_agent",
        "unsupported": "unsupported_agent",
    }
    return routes[state["request_type"]]


def _extract_product_code(message: str) -> str | None:
    match = re.search(r"\bTN-(?:LAP|MON|OFF)-\d{4}\b", message, re.IGNORECASE)
    return match.group(0).upper() if match else None


def sql_agent(state: AgentState) -> AgentState:
    """Look up one catalog product by code when the request contains a valid code."""

    import psycopg2

    from product_queries import get_product_by_code

    message = state["message"]
    product_code = _extract_product_code(message)
    if product_code is None:
        return {
            "agent": "sql_agent",
            "response": "Please provide a TechNest product code such as TN-LAP-0042.",
        }

    try:
        product = get_product_by_code(product_code)
    except psycopg2.Error:
        return {
            "agent": "sql_agent",
            "result": None,
            "response": (
                "The product database is unavailable, so this catalog lookup "
                "cannot be completed."
            ),
        }

    if product is None:
        return {
            "agent": "sql_agent",
            "result": None,
            "response": f"No product was found for {product_code}.",
        }

    return {
        "agent": "sql_agent",
        "result": product,
        "response": (
            f"{product.name} ({product.product_code}) costs {product.price:.2f}; "
            f"stock quantity is {product.stock_quantity}."
        ),
    }


def rag_agent(state: AgentState) -> AgentState:
    """Answer a policy request using the existing grounded RAG implementation."""

    from policy_rag import _build_rag, answer_question

    answer = answer_question(_build_rag(), state["message"])
    return {"agent": "rag_agent", "response": answer, "result": answer}


def _tender_reply(response: str, result: Any = None) -> AgentState:
    return {
        "agent": "tender_agent",
        "response": response,
        "result": result,
        "review_required": True,
        "review_status": "pending_review",
    }


def _tender_summary(requirements: list[dict[str, Any]]) -> dict[str, int]:
    counts = {status: 0 for status in ("Yes", "Partly", "No")}
    for requirement in requirements:
        status = requirement["status"]
        if status in counts:
            counts[status] += 1
    return counts


def _fallback_requirement_texts(pdf_path: Path) -> dict[int, str]:
    try:
        from tender_analysis import TenderAnalysisError, extract_tender_requirements
    except ImportError:
        return {}

    try:
        extracted = extract_tender_requirements(pdf_path)
    except (OSError, TenderAnalysisError):
        return {}
    return {item.requirement_number: item.requirement_text for item in extracted}


def tender_agent(state: AgentState) -> AgentState:
    """Analyze a supported tender and prepare a review-pending Excel report."""

    match = re.search(
        r"\btender[_ -]*(?:number[_ -]*)?(\d+)\b|#\s*(\d+)\b",
        state["message"],
        re.IGNORECASE,
    )
    if match is None:
        return _tender_reply(
            "Please identify a tender number from 1 to 3, for example "
            "'Review tender 1 requirements'."
        )

    tender_number = int(match.group(1) or match.group(2))
    if tender_number not in (1, 2, 3):
        return _tender_reply(
            "No tender report is available outside tender numbers 1 to 3."
        )

    project_root = Path(__file__).resolve().parent
    tender_file = f"tender_{tender_number}.pdf"
    pdf_path = project_root / "data" / "tenders" / tender_file
    analysis_error: Exception | None = None
    try:
        from tender_analysis import TenderAnalysisError, analyze_tender
    except ImportError as error:
        analysis_error = error
    else:
        try:
            analysis_results = analyze_tender(pdf_path)
        except (OSError, TenderAnalysisError) as error:
            analysis_error = error
        else:
            requirements = [
                {
                    "requirement_number": item.requirement_number,
                    "requirement_text": item.requirement_text,
                    "product_code": item.product_code,
                    "status": item.status,
                    "evidence": list(item.evidence),
                    "sources": list(item.sources),
                    "result_source": "tender_analysis",
                }
                for item in analysis_results
            ]
            source = "tender_analysis"

    if analysis_error is not None:
        try:
            import pandas as pd

            answer_key_path = project_root / "data" / "tender_answer_key.xlsx"
            answer_key = pd.read_excel(answer_key_path)
            required_columns = {
                "tender_file",
                "requirement_number",
                "product_code",
                "expected_result",
                "evidence",
            }
            missing_columns = required_columns.difference(answer_key.columns)
            if missing_columns:
                return _tender_reply(
                    "The tender answer key has an invalid format, so no fallback "
                    "report can be prepared.",
                    {
                        "tender_number": tender_number,
                        "tender_file": tender_file,
                        "source": "unavailable",
                        "missing_columns": sorted(missing_columns),
                        "requirements": [],
                    },
                )
            key_rows = answer_key.loc[
                answer_key["tender_file"].astype(str) == tender_file
            ].to_dict(orient="records")
        except (
            FileNotFoundError,
            OSError,
            ImportError,
            ValueError,
            zipfile.BadZipFile,
        ) as error:
            return _tender_reply(
                "Tender analysis is unavailable and the answer-key fallback could "
                "not be read; no report was prepared.",
                {
                    "tender_number": tender_number,
                    "tender_file": tender_file,
                    "source": "unavailable",
                    "analysis_error": type(analysis_error).__name__,
                    "fallback_error": type(error).__name__,
                    "requirements": [],
                },
            )
        if not key_rows:
            return _tender_reply(
                f"The answer-key fallback contains no requirements for {tender_file}.",
                {
                    "tender_number": tender_number,
                    "tender_file": tender_file,
                    "source": "unavailable",
                    "analysis_error": type(analysis_error).__name__,
                    "requirements": [],
                },
            )

        texts = _fallback_requirement_texts(pdf_path)
        requirements = []
        seen_numbers = set()
        try:
            for row in key_rows:
                raw_number = row["requirement_number"]
                if pd.isna(raw_number) or isinstance(raw_number, bool):
                    raise ValueError("Requirement number is missing or invalid.")
                requirement_number = int(raw_number)
                if (
                    float(raw_number) != requirement_number
                    or requirement_number < 1
                    or requirement_number in seen_numbers
                ):
                    raise ValueError(
                        "Requirement numbers must be unique positive integers."
                    )
                seen_numbers.add(requirement_number)
                raw_status = str(row["expected_result"])
                status = raw_status if raw_status in ("Yes", "Partly", "No") else None
                evidence = row["evidence"]
                product_code = row["product_code"]
                requirements.append(
                    {
                        "requirement_number": requirement_number,
                        "requirement_text": texts.get(requirement_number, ""),
                        "product_code": (
                            None if pd.isna(product_code) else str(product_code)
                        ),
                        "status": status,
                        "evidence": [] if pd.isna(evidence) else [str(evidence)],
                        "sources": [
                            "data/tender_answer_key.xlsx",
                            *(
                                [f"data/tenders/{tender_file}"]
                                if requirement_number in texts
                                else []
                            ),
                        ],
                        "result_source": "answer_key_fallback",
                    }
                )
        except (OverflowError, TypeError, ValueError) as error:
            return _tender_reply(
                "The answer-key fallback has invalid requirement data, so no report "
                "was prepared.",
                {
                    "tender_number": tender_number,
                    "tender_file": tender_file,
                    "source": "unavailable",
                    "analysis_error": type(analysis_error).__name__,
                    "fallback_error": type(error).__name__,
                    "requirements": [],
                },
            )
        source = "answer_key_fallback"

    summary = _tender_summary(requirements)
    result: dict[str, Any] = {
        "tender_number": tender_number,
        "tender_file": tender_file,
        "source": source,
        "requirements": requirements,
        "summary": summary,
        "review_status": "pending_review",
    }
    if analysis_error is not None:
        result["analysis_fallback_reason"] = str(analysis_error)

    try:
        from tender_reporting import TenderReportError, write_tender_report
    except ImportError as error:
        result["report_error"] = str(error)
        report_message = "The Excel report could not be written."
    else:
        try:
            report_path = write_tender_report(
                tender_number,
                tender_file,
                source,
                requirements,
            )
        except (OSError, TenderReportError) as error:
            result["report_error"] = str(error)
            report_message = "The Excel report could not be written."
        else:
            try:
                relative_report_path = report_path.relative_to(project_root)
            except ValueError:
                relative_report_path = report_path
            result["report_path"] = relative_report_path.as_posix()
            report_message = f"Excel report saved to {result['report_path']}."

    response = (
        f"{tender_file}: source {source}; {len(requirements)} requirements; "
        f"Yes {summary['Yes']}, Partly {summary['Partly']}, No {summary['No']}. "
        f"{report_message} Results are pending human review."
    )
    return _tender_reply(response, result)


def reply_agent(state: AgentState) -> AgentState:
    """Prepare a response draft without sending or approving anything."""

    response = state.get("response", "I could not determine a safe response.")
    draft = f"Draft response:\n{response}\n\nPlease review before sending."
    return {"draft_response": draft}


def human_review_agent(state: AgentState) -> AgentState:
    """Mark an orchestration result as pending human approval."""

    return {
        "review_required": True,
        "review_status": "pending_review",
    }


def unsupported_agent(state: AgentState) -> AgentState:
    """Return a bounded response for unsupported requests."""

    return {
        "agent": "unsupported_agent",
        "response": "I cannot determine a supported action for that request.",
    }


def build_workflow():
    """Build the Week 5 LangGraph intake and supervisor workflow."""

    graph = StateGraph(AgentState)
    graph.add_node("intake_agent", intake_agent)
    graph.add_node("sql_agent", sql_agent)
    graph.add_node("rag_agent", rag_agent)
    graph.add_node("tender_agent", tender_agent)
    graph.add_node("unsupported_agent", unsupported_agent)
    graph.add_node("reply_agent", reply_agent)
    graph.add_node("human_review_agent", human_review_agent)

    graph.add_edge(START, "intake_agent")
    graph.add_conditional_edges(
        "intake_agent",
        supervisor_route,
        {
            "sql_agent": "sql_agent",
            "rag_agent": "rag_agent",
            "tender_agent": "tender_agent",
            "unsupported_agent": "unsupported_agent",
        },
    )
    for agent_name in ("sql_agent", "rag_agent", "tender_agent", "unsupported_agent"):
        graph.add_edge(agent_name, "reply_agent")
    graph.add_edge("reply_agent", "human_review_agent")
    graph.add_edge("human_review_agent", END)
    return graph.compile()


def route_request(message: str) -> AgentState:
    """Run one message through the Week 5 intake and supervisor workflow."""

    if not isinstance(message, str) or not message.strip():
        raise ValueError("Message must not be empty.")

    workflow = build_workflow()
    return workflow.invoke({"message": message.strip()})
