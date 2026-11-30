"""Week 5 intake and supervisor routing for TechNest Assist."""

from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph

RequestType = Literal["product", "company", "tender", "unsupported"]


class AgentState(TypedDict, total=False):
    message: str
    request_type: RequestType
    reason: str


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


def build_workflow():
    """Build the Monday LangGraph routing scaffold."""

    graph = StateGraph(AgentState)
    graph.add_node("intake_agent", intake_agent)

    def placeholder_agent(name: str):
        def node(state: AgentState) -> AgentState:
            return {"reason": f"{name}: {state['reason']}"}

        return node

    graph.add_node("sql_agent", placeholder_agent("SQL agent routed"))
    graph.add_node("rag_agent", placeholder_agent("RAG agent routed"))
    graph.add_node("tender_agent", placeholder_agent("Tender agent routed"))
    graph.add_node("unsupported_agent", placeholder_agent("Unsupported agent routed"))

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
    graph.add_edge("sql_agent", END)
    graph.add_edge("rag_agent", END)
    graph.add_edge("tender_agent", END)
    graph.add_edge("unsupported_agent", END)
    return graph.compile()


def route_request(message: str) -> AgentState:
    """Run one message through the Week 5 intake and supervisor workflow."""

    if not isinstance(message, str) or not message.strip():
        raise ValueError("Message must not be empty.")

    workflow = build_workflow()
    return workflow.invoke({"message": message.strip()})
