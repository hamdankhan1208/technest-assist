"""Streamlit workspace for session-scoped human review of TechNest requests."""

from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

import streamlit as st

from agent_orchestration import route_request
from observability import record_review_decision as record_review_metric

PROJECT_ROOT = Path(__file__).resolve().parent
LOGO_PATH = PROJECT_ROOT / "assets" / "technest_logo_transparent_500x500.png"
THINKING_ANIMATION_PATH = PROJECT_ROOT / "assets" / "technest_animation.svg"
REVIEW_DECISIONS = ("approved", "rejected")
REQUIREMENT_STATUS_MARKERS = {
    "Yes": "🟢",
    "Partly": "🟡",
    "No": "🔴",
}
UNVERIFIED_STATUS_MARKER = "⚪"


def create_review_item(
    message: str, result: dict[str, Any], *, item_id: str | None = None
) -> dict[str, Any]:
    """Store the orchestration output with a separate, editable draft."""

    draft = result.get("draft_response", "")
    return {
        "id": item_id or uuid4().hex,
        "message": message,
        "request_type": result.get("request_type", "unsupported"),
        "agent": result.get("agent", "unknown"),
        "response": result.get("response", ""),
        "result": result.get("result"),
        "generated_draft_response": draft,
        "draft_response": draft,
        "draft_edited": False,
        "guardrail_blocked": result.get("guardrail_blocked", False),
        "guardrail_reason": result.get("guardrail_reason", ""),
        "llm_error": result.get("llm_error", ""),
        "llm_error_details": result.get("llm_error_details", ""),
        "llm_provider": result.get("llm_provider", ""),
        "review_state": result.get("review_status", "pending_review"),
    }


def save_draft(item: dict[str, Any], draft: str) -> None:
    """Edit only the response draft; keep analysis and evidence unchanged."""

    if not isinstance(draft, str):
        raise ValueError("Draft response must be text.")
    item["draft_response"] = draft
    item["draft_edited"] = draft != item["generated_draft_response"]


def record_review_decision(
    item: dict[str, Any], decision: Literal["approved", "rejected"]
) -> None:
    """Record an explicit, session-local decision for a pending item."""

    if decision not in REVIEW_DECISIONS:
        raise ValueError("Decision must be approved or rejected.")
    if item.get("review_state") != "pending_review":
        raise ValueError("Only pending requests can be approved or rejected.")
    item["review_state"] = decision
    record_review_metric(decision)


def filter_queue(
    items: list[dict[str, Any]],
    *,
    query: str = "",
    request_type: str = "All request types",
    review_state: str = "All review states",
) -> list[dict[str, Any]]:
    """Filter real session items using fields returned by orchestration."""

    normalized_query = query.strip().casefold()
    return [
        item
        for item in items
        if (request_type == "All request types" or item["request_type"] == request_type)
        and (
            review_state == "All review states" or item["review_state"] == review_state
        )
        and (
            not normalized_query
            or normalized_query in item["message"].casefold()
            or normalized_query in item["response"].casefold()
            or normalized_query in item["draft_response"].casefold()
        )
    ]


def existing_report_path(item: dict[str, Any]) -> Path | None:
    """Return only an existing report inside the repository root."""

    result = item.get("result")
    if not isinstance(result, dict) or result.get("report_error"):
        return None
    report_value = result.get("report_path")
    if not isinstance(report_value, str) or not report_value.strip():
        return None

    candidate = Path(report_value)
    if not candidate.is_absolute():
        candidate = PROJECT_ROOT / candidate
    resolved = candidate.resolve()
    if not resolved.is_relative_to(PROJECT_ROOT) or not resolved.is_file():
        return None
    return resolved


def _report_label(item: dict[str, Any]) -> str:
    if item["request_type"] != "tender":
        return "Not applicable"
    if existing_report_path(item) is not None:
        return "Available"
    result = item.get("result")
    if isinstance(result, dict) and result.get("report_error"):
        return "Unavailable - report write failed"
    if isinstance(result, dict) and result.get("source") == "unavailable":
        return "Unavailable - no report was prepared"
    return "No report available"


def _format_type(request_type: str) -> str:
    return {
        "company": "Policy / company",
        "product": "Product lookup",
        "tender": "Tender review",
        "unsupported": "Unsupported request",
    }.get(request_type, "Unknown request type")


def _theme_stylesheet(dark_mode: bool) -> str:
    if dark_mode:
        colors = {
            "primary-color": "#72EFDE",
            "background-color": "#07111D",
            "secondary-background-color": "#0B1425",
            "text-color": "#EAF3F2",
            "muted-color": "#9AAEB8",
            "border-color": "#243746",
            "surface-color": "#101F2D",
            "alert-info-background": "#10243A",
            "alert-info-text": "#D8E8F7",
            "alert-success-background": "#102B23",
            "alert-success-text": "#C9F0D8",
            "alert-warning-background": "#332A17",
            "alert-warning-text": "#FFE8A3",
            "alert-error-background": "#351E20",
            "alert-error-text": "#FFD8D5",
        }
    else:
        colors = {
            "primary-color": "#006B63",
            "background-color": "#F4F7F8",
            "secondary-background-color": "#FFFFFF",
            "text-color": "#10212C",
            "muted-color": "#536773",
            "border-color": "#DCE5E8",
            "surface-color": "#FFFFFF",
            "alert-info-background": "#EAF2F8",
            "alert-info-text": "#183B56",
            "alert-success-background": "#E9F5EC",
            "alert-success-text": "#205B35",
            "alert-warning-background": "#FFF5DB",
            "alert-warning-text": "#644A0B",
            "alert-error-background": "#FCECEB",
            "alert-error-text": "#792D2A",
        }
    declarations = "; ".join(f"--{name}: {value}" for name, value in colors.items())
    color_scheme = "dark" if dark_mode else "light"
    logo_filter = "brightness(0) invert(1)" if dark_mode else "none"
    return f"""<style>
    :root,
    .stApp,
    [data-testid="stAppViewContainer"],
    [data-testid="stSidebar"] {{
        color-scheme: {color_scheme};
        {declarations};
    }}
    .stApp,
    [data-testid="stAppViewContainer"] {{
        background: var(--background-color);
        color: var(--text-color);
    }}
    [data-testid="stSidebar"],
    [data-testid="stSidebar"] > div:first-child {{
        background: var(--secondary-background-color);
        color: var(--text-color);
        border-right: 1px solid var(--border-color);
    }}
    [data-testid="stSidebar"] img {{ filter: {logo_filter}; }}
    [data-testid="stSidebarUserContent"] {{ padding-bottom: 1rem; }}
    [data-testid="stSidebar"] [class*="st-key-sidebar-layout"] {{
        box-sizing: border-box;
        display: flex;
        flex-direction: column;
        min-height: calc(100vh - 6rem);
    }}
    [data-testid="stSidebar"] [class*="st-key-sidebar-layout"] > [data-testid="stLayoutWrapper"]:has(> [class*="st-key-sidebar-theme-card"]) {{
        margin-top: auto;
    }}
    [data-testid="stSidebar"] [class*="st-key-sidebar-theme-card"] {{
        box-sizing: border-box;
        width: 100%;
        padding: 0.75rem 1rem;
        background: var(--surface-color);
        color: var(--text-color);
        border: 1px solid var(--border-color);
        border-radius: 14px;
    }}
    [data-testid="stSidebar"] [class*="st-key-sidebar-theme-card"] [data-testid="stHorizontalBlock"] {{
        align-items: center;
    }}
    [data-testid="stSidebar"] [class*="st-key-sidebar-theme-card"] [data-testid="stMarkdownContainer"] {{
        margin-bottom: 0;
    }}
    [data-testid="stSidebar"] [class*="st-key-sidebar-theme-card"] [data-testid="stMarkdownContainer"] p {{
        margin: 0;
        color: var(--text-color);
        line-height: 1.2;
    }}
    [data-testid="stHeader"] {{ background: transparent; }}
    [data-testid="stMainBlockContainer"] {{
        max-width: 1440px;
        padding: 2rem 2rem 4rem;
    }}
    [data-testid="stCaptionContainer"] {{
        color: var(--muted-color);
        line-height: 1.65;
    }}
    [data-testid="stWidgetLabel"],
    [data-testid="stWidgetLabel"] *,
    [data-testid="stForm"] label,
    [data-testid="stForm"] label * {{
        color: var(--text-color);
        opacity: 1;
    }}
    [data-testid="stMarkdownContainer"],
    [data-testid="stText"] {{
        color: var(--text-color);
        overflow-wrap: anywhere;
    }}
    [data-testid="stMarkdownContainer"] p,
    [data-testid="stMarkdownContainer"] li,
    [data-testid="stText"] * {{ color: inherit; overflow-wrap: anywhere; }}
    [data-testid="stForm"],
    [data-testid="stMetric"] {{
        box-sizing: border-box;
        background: var(--surface-color);
        color: var(--text-color);
        border: 1px solid var(--border-color);
        border-radius: 14px;
    }}
    [data-testid="stForm"] {{ padding: 1rem; }}
    [data-testid="stMetric"] {{ padding: 1rem; }}
    [data-testid="stMetricLabel"],
    [data-testid="stMetricValue"],
    [data-testid="stMetricDelta"] {{ color: var(--text-color); }}
    [class*="st-key-review-card-"] {{
        box-sizing: border-box;
        width: 100%;
        max-width: 100%;
        min-width: 0;
        overflow-wrap: anywhere;
        background: var(--surface-color);
        color: var(--text-color);
        border: 1px solid var(--border-color);
        border-radius: 14px;
        padding: 1rem;
        box-shadow: 0 2px 8px rgba(16, 33, 44, 0.06);
    }}
    [data-testid="stTabs"] [role="tab"],
    [data-testid="stTabs"] [role="tab"] * {{
        color: var(--muted-color);
        opacity: 1;
    }}
    [data-testid="stTabs"] [role="tab"][aria-selected="true"],
    [data-testid="stTabs"] [role="tab"][aria-selected="true"] * {{
        color: var(--primary-color);
    }}
    [data-testid="stExpander"] details,
    [data-testid="stExpander"] summary {{
        background: var(--surface-color);
        color: var(--text-color);
        border-color: var(--border-color);
    }}
    [data-testid="stTextArea"] textarea,
    [data-testid="stTextInput"] input {{
        background: var(--secondary-background-color);
        color: var(--text-color);
        border: 1px solid var(--border-color);
        border-radius: 10px;
        box-shadow: none;
    }}
    [data-testid="stTextArea"] textarea::placeholder,
    [data-testid="stTextInput"] input::placeholder {{ color: var(--muted-color); }}
    [data-testid="stTextArea"] textarea:focus-visible,
    [data-testid="stTextInput"] input:focus-visible {{
        outline: 3px solid var(--primary-color);
        outline-offset: 2px;
    }}
    [data-testid="stSelectbox"] [role="group"] {{
        background: var(--secondary-background-color) !important;
        color: var(--text-color) !important;
        border: 1px solid var(--border-color) !important;
        border-radius: 10px !important;
        box-shadow: none !important;
    }}
    [data-testid="stSelectbox"] [role="combobox"] {{
        background: transparent !important;
        color: var(--text-color) !important;
        border: 0 !important;
        box-shadow: none !important;
    }}
    [data-testid="stSelectbox"] button[aria-label="Open"] {{
        background: transparent !important;
        color: var(--muted-color) !important;
        border: 0 !important;
        border-radius: 0 !important;
        box-shadow: none !important;
    }}
    [data-testid="stSelectbox"] button[aria-label="Open"] svg {{ color: inherit !important; }}
    [data-testid="stSelectbox"] [role="group"]:focus-within {{
        outline: 3px solid var(--primary-color) !important;
        outline-offset: 2px;
    }}
    [role="listbox"],
    [role="option"] {{
        background: var(--surface-color);
        color: var(--text-color);
        border-color: var(--border-color);
    }}
    [role="option"]:hover,
    [role="option"][aria-selected="true"] {{ background: var(--secondary-background-color); }}
    [data-testid="stMarkdownContainer"] pre,
    [data-testid="stMarkdownContainer"] code {{
        background: var(--secondary-background-color);
        color: var(--text-color);
        overflow-wrap: anywhere;
    }}
    button[kind="secondary"],
    [data-testid="stFormSubmitButton"] button:not([kind="primary"]) {{
        background: var(--surface-color);
        color: var(--text-color);
        border: 1px solid var(--border-color);
        box-shadow: none;
    }}
    button[kind="primary"] {{
        background: var(--primary-color);
        color: var(--background-color);
        border-radius: 10px;
        font-weight: 650;
    }}
    button[kind="primary"]:hover,
    button[kind="secondary"]:hover {{ border-color: var(--primary-color); }}
    [data-testid="stAlert"] {{ color: var(--text-color); }}
    [data-testid="stAlertContainer"] {{ border-radius: 12px; }}
    [data-testid="stAlertContainer"]:has([data-testid="stAlertContentInfo"]) {{
        background: var(--alert-info-background);
        color: var(--alert-info-text);
    }}
    [data-testid="stAlertContainer"]:has([data-testid="stAlertContentSuccess"]) {{
        background: var(--alert-success-background);
        color: var(--alert-success-text);
    }}
    [data-testid="stAlertContainer"]:has([data-testid="stAlertContentWarning"]) {{
        background: var(--alert-warning-background);
        color: var(--alert-warning-text);
    }}
    [data-testid="stAlertContainer"]:has([data-testid="stAlertContentError"]) {{
        background: var(--alert-error-background);
        color: var(--alert-error-text);
    }}
    [data-testid^="stAlertContent"] {{
        background: transparent;
        color: inherit;
        border: 0;
        border-radius: 0;
    }}
    [data-testid^="stAlertContent"] *,
    [data-testid="stAlertTitle"] {{ color: inherit; }}
    button:focus-visible,
    a:focus-visible,
    [role="tab"]:focus-visible,
    [data-testid="stExpander"] summary:focus-visible {{
        outline: 3px solid var(--primary-color);
        outline-offset: 2px;
    }}
    @media (prefers-reduced-motion: no-preference) {{
        button[kind="primary"], button[kind="secondary"] {{
            transition: background-color 140ms ease, border-color 140ms ease;
        }}
    }}
    @media (max-width: 720px) {{
        [data-testid="stMainBlockContainer"] {{ padding: 1rem 1rem 3rem; }}
        [class*="st-key-review-card-"] {{ padding: 0.75rem; }}
        [data-testid="stMetric"] {{ padding: 0.75rem; }}
    }}
    </style>"""


_REQUEST_STARTERS = {
    "Product lookup": "Is product TN-LAP-0001 in stock?",
    "Policy question": "What is the hardware warranty period?",
    "Tender review": "Review tender 1 requirements",
}


def _use_request_starter(prompt: str) -> None:
    st.session_state.request_message = prompt


def _process_submitted_request(message: str, status_placeholder: Any) -> None:
    try:
        with status_placeholder.container():
            animation_col, status_col = st.columns([0.3, 8], gap="small")
            with animation_col:
                st.image(
                    str(THINKING_ANIMATION_PATH),
                    width=24,
                    alt="TechNest Assist logo rotating during analysis",
                )
            with status_col:
                st.write("Analyzing request...")
        result = route_request(message.strip())
    except (ImportError, OSError, RuntimeError, ValueError) as error:
        status_placeholder.error(
            "The request could not be analyzed. No queue item was created. "
            f"Details: {error}"
        )
    else:
        item = create_review_item(message.strip(), result)
        st.session_state.review_items.append(item)
        st.session_state.selected_item_id = item["id"]
        st.session_state.workspace_view = "Request detail"
        st.rerun()


def _render_queue(items: list[dict[str, Any]]) -> None:
    st.header("Review queue")
    st.write(
        "Turn a customer or procurement request into a source-backed draft for review."
    )
    st.caption(
        "This is a session-only workspace. Nothing is sent, shared, or saved to a team queue."
    )

    with st.expander("New request", expanded=not items):
        st.caption("Start with a common request type, or write your own below.")
        starter_columns = st.columns(3)
        for column, (label, prompt) in zip(starter_columns, _REQUEST_STARTERS.items()):
            with column:
                st.button(
                    label,
                    key=f"starter_{label}",
                    on_click=_use_request_starter,
                    args=(prompt,),
                    use_container_width=True,
                )
        with st.form("request_intake", clear_on_submit=False):
            message = st.text_area(
                "Request text",
                key="request_message",
                height=100,
                placeholder="Enter a product, policy, or tender request.",
            )
            submitted = st.form_submit_button("Analyze request", type="primary")

    analysis_status = st.empty()
    if submitted and not message.strip():
        st.error("Enter a request before submitting it.")

    if not items:
        st.info(
            "The queue is empty. Enter a real request above to create a review item. "
            "This workspace does not add sample or fabricated requests."
        )
        if submitted and message.strip():
            _process_submitted_request(message, analysis_status)
        return

    pending = sum(item["review_state"] == "pending_review" for item in items)
    approved = sum(item["review_state"] == "approved" for item in items)
    rejected = sum(item["review_state"] == "rejected" for item in items)
    metric_columns = st.columns(3)
    metric_columns[0].metric("Needs review", pending)
    metric_columns[1].metric("Approved", approved)
    metric_columns[2].metric("Rejected", rejected)

    types = sorted({item["request_type"] for item in items})
    states = sorted({item["review_state"] for item in items})
    search_col, type_col, state_col = st.columns([2, 1, 1])
    query = search_col.text_input(
        "Search requests", placeholder="Request, response, or draft"
    )
    selected_type = type_col.selectbox(
        "Request type",
        ["All request types", *types],
        format_func=lambda value: (
            value if value == "All request types" else _format_type(value)
        ),
    )
    selected_state = state_col.selectbox(
        "Review state",
        ["All review states", *states],
        format_func=lambda value: (
            value.replace("_", " ").capitalize()
            if value != "All review states"
            else value
        ),
    )
    visible_items = filter_queue(
        items,
        query=query,
        request_type=selected_type,
        review_state=selected_state,
    )
    st.caption(f"Showing {len(visible_items)} of {len(items)} session requests.")

    if not visible_items:
        st.info("No requests match these filters. Change a filter or search term.")
        if submitted and message.strip():
            _process_submitted_request(message, analysis_status)
        return

    for item in visible_items:
        summary = " ".join(item["message"].split())
        if len(summary) > 160:
            summary = f"{summary[:157]}..."
        with st.container(key=f"review-card-{item['id']}"):
            summary_col, action_col = st.columns([5, 1], vertical_alignment="center")
            with summary_col:
                st.subheader(
                    f"{_format_type(item['request_type'])} | "
                    f"{item['review_state'].replace('_', ' ').capitalize()}"
                )
                st.text(summary)
                st.caption(f"Request {item['id'][:8]} | Report: {_report_label(item)}")
            with action_col:
                if st.button(
                    "Open", key=f"open_{item['id']}", use_container_width=True
                ):
                    st.session_state.selected_item_id = item["id"]
                    st.session_state.workspace_view = "Request detail"
                    st.rerun()

    if submitted and message.strip():
        _process_submitted_request(message, analysis_status)


def _render_product_evidence(result: Any) -> None:
    if result is None:
        st.info("The product route returned no product record.")
        return

    if isinstance(result, dict) and "products" in result:
        products = result.get("products", ())
        missing_codes = result.get("missing_codes", ())
        for product in products:
            _render_product_record(product)
        for code in missing_codes:
            st.warning(f"No product was found for {code}.")
        if not products and not missing_codes:
            st.info("The catalog returned no matching product records.")
        return

    if hasattr(result, "product_code"):
        _render_product_record(result)
    else:
        st.info("The product route returned no separately structured evidence.")


def _render_product_record(product: Any) -> None:
    st.text(f"Product code: {product.product_code}")
    st.text(f"Product: {product.name}")
    st.text(f"Price: {product.price}")
    st.text(f"Stock quantity: {product.stock_quantity}")
    if hasattr(product, "category"):
        st.text(f"Category: {product.category}")
    st.caption("Evidence source: PostgreSQL read-only product lookup.")


def _render_tender_evidence(result: dict[str, Any]) -> None:
    source = result.get("source", "unavailable")
    if source == "tender_analysis":
        st.write(
            "**Analysis source:** Tender analysis using product and certificate data."
        )
    elif source == "answer_key_fallback":
        st.warning(
            "**Answer-key fallback:** These results come from "
            "`data/tender_answer_key.xlsx`, not a completed live tender analysis."
        )
    else:
        st.error("Tender evidence is unavailable; no verified requirements are shown.")

    if result.get("analysis_fallback_reason"):
        st.warning("Analysis used the answer-key fallback after a source error.")
        st.text(f"Fallback reason: {result['analysis_fallback_reason']}")

    requirements = result.get("requirements", [])
    if not requirements:
        st.info("No requirement-level evidence is available for this request.")
        return

    counts = {status: 0 for status in ("Yes", "Partly", "No")}
    for requirement in requirements:
        if requirement.get("status") in counts:
            counts[requirement["status"]] += 1
    st.write(
        f"**Requirement counts:** Yes {counts['Yes']} | Partly {counts['Partly']} | "
        f"No {counts['No']}"
    )

    for requirement in requirements:
        status = requirement.get("status")
        displayed_status = status if status in counts else "Unverified"
        marker = REQUIREMENT_STATUS_MARKERS.get(
            displayed_status, UNVERIFIED_STATUS_MARKER
        )
        label = (
            f"{marker} Requirement {requirement.get('requirement_number', 'unknown')} "
            f"· {displayed_status} · "
            f"{requirement.get('product_code') or 'Product not identified'}"
        )
        with st.expander(label):
            if displayed_status == "Yes":
                st.success("Status: Yes")
            elif displayed_status == "Partly":
                st.warning("Status: Partly")
            elif displayed_status == "No":
                st.error("Status: No")
            else:
                st.info("Status: Unverified")
            st.text(
                requirement.get("requirement_text") or "Requirement text unavailable."
            )
            evidence = requirement.get("evidence") or []
            st.write("**Supporting evidence**")
            if evidence:
                for entry in evidence:
                    st.text(entry)
            else:
                st.write("No supporting evidence was returned.")
            if requirement.get("issue"):
                st.warning("Analysis note")
                st.text(requirement["issue"])
            sources = requirement.get("sources") or []
            st.write("**Sources**")
            if sources:
                for source_label in sources:
                    st.text(source_label)
            else:
                st.write("No source labels were returned.")
            st.caption(f"Result source: {requirement.get('result_source', source)}")


def _render_evidence(item: dict[str, Any]) -> None:
    st.subheader("Supporting evidence")
    result = item.get("result")
    if item["request_type"] == "tender":
        if isinstance(result, dict):
            _render_tender_evidence(result)
        else:
            st.info("No structured tender evidence was returned.")
    elif item["request_type"] == "product":
        _render_product_evidence(result)
    elif item["request_type"] == "company":
        st.write(
            "The policy response below may include source labels. This workflow "
            "does not return separate policy excerpts."
        )
    else:
        st.info("This request was classified as unsupported; no evidence was returned.")


def _render_report(item: dict[str, Any]) -> None:
    st.subheader("Tender report")
    report_path = existing_report_path(item)
    if report_path is not None:
        try:
            report_data = report_path.read_bytes()
        except OSError as error:
            st.error(f"The existing report could not be read: {error}")
            return
        st.text(f"Available report: {report_path.relative_to(PROJECT_ROOT).as_posix()}")
        st.download_button(
            "Download existing Excel report",
            data=report_data,
            file_name=report_path.name,
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key=f"download_{item['id']}",
        )
        return

    result = item.get("result")
    if isinstance(result, dict) and result.get("report_error"):
        st.error(f"Report generation failed: {result['report_error']}")
    elif isinstance(result, dict) and result.get("source") == "unavailable":
        st.error(
            "No report was prepared because tender analysis and fallback were unavailable."
        )
    else:
        st.info("No existing report is available for this request.")


def _render_review_controls(item: dict[str, Any]) -> None:
    st.subheader("Human review")
    state = item["review_state"]
    st.write(f"**Current review state:** `{state}`")
    st.caption(
        "This is a local review decision for this browser session only. It does not "
        "send email, distribute a report, or call an approval service."
    )

    if state != "pending_review":
        st.info(
            f"This item was marked {state}. Its review decision cannot be changed here."
        )
        return

    pending_decision = st.session_state.get("pending_decision")
    if pending_decision and st.session_state.get("pending_decision_item") == item["id"]:
        action = pending_decision.capitalize()
        with st.form(f"confirm_{item['id']}_{pending_decision}"):
            st.warning(
                f"Confirm that you want to mark this item {pending_decision}. "
                "This only changes the session-local review state; it will not be sent or distributed."
            )
            confirmed = st.form_submit_button(f"Confirm {action}", type="primary")
            cancelled = st.form_submit_button("Cancel")
        if confirmed:
            record_review_decision(item, pending_decision)
            st.session_state.pop("pending_decision", None)
            st.session_state.pop("pending_decision_item", None)
            st.rerun()
        if cancelled:
            st.session_state.pop("pending_decision", None)
            st.session_state.pop("pending_decision_item", None)
            st.rerun()
        return

    st.write(
        "Choose a review decision. You will be asked to confirm it before it is recorded."
    )
    if st.button("Approve review", key=f"approve_{item['id']}"):
        st.session_state.pending_decision = "approved"
        st.session_state.pending_decision_item = item["id"]
        st.rerun()
    if st.button("Reject review", key=f"reject_{item['id']}"):
        st.session_state.pending_decision = "rejected"
        st.session_state.pending_decision_item = item["id"]
        st.rerun()


def _render_detail(item: dict[str, Any]) -> None:
    if st.button("Back to review queue", key="back_to_queue"):
        st.session_state.workspace_view = "Review queue"
        st.rerun()

    st.header(f"{_format_type(item['request_type'])} request")
    st.caption(
        f"Request {item['id'][:8]} | "
        f"{item['review_state'].replace('_', ' ').capitalize()}"
    )
    if item.get("guardrail_blocked"):
        st.error(
            "Guardrail: "
            + (item.get("guardrail_reason") or "This request was blocked.")
        )

    tab_labels = ["Overview", "Draft & review", "Evidence"]
    if item["request_type"] == "tender":
        tab_labels.append("Tender report")
    tabs = st.tabs(tab_labels)

    with tabs[0]:
        request_col, response_col = st.columns(2, gap="large")
        with request_col:
            st.subheader("Original request")
            st.markdown(item["message"])
        with response_col:
            st.subheader("Generated response")
            st.markdown(item["response"] or "The workflow returned no response text.")
            if item.get("llm_error"):
                provider = item.get("llm_provider") or "unknown provider"
                details = item.get("llm_error_details")
                st.warning(
                    f"The {provider} draft could not be used "
                    f"({details or item['llm_error']}); showing the verified SQL fallback."
                )
        if item["request_type"] == "tender":
            result = item.get("result")
            if (
                isinstance(result, dict)
                and result.get("review_status") == "pending_review"
            ):
                if item["review_state"] == "pending_review":
                    st.warning("Tender results are pending human review.")
                else:
                    st.info(
                        "The tender analysis was generated as pending review. "
                        f"This session now records {item['review_state']}."
                    )
            if (
                isinstance(result, dict)
                and result.get("source") == "answer_key_fallback"
            ):
                st.warning(
                    "The displayed tender analysis uses the answer-key fallback."
                )

    with tabs[1]:
        st.subheader("Editable draft response")
        st.caption(
            "Changes stay in this browser session. They do not change the analysis or "
            "send anything."
        )
        draft_key = f"draft_text_{item['id']}"
        if draft_key not in st.session_state:
            st.session_state[draft_key] = item["draft_response"]
        with st.form(f"draft_form_{item['id']}"):
            edited_draft = st.text_area(
                "Draft response text", key=draft_key, height=180
            )
            saved = st.form_submit_button("Save draft edit", type="primary")
        if saved:
            save_draft(item, edited_draft)
            st.success("Draft edit saved for this browser session only.")
        if item["draft_edited"]:
            st.caption("Edited draft | distinct from the generated response")
        preview_col, review_col = st.columns([3, 2], gap="large")
        with preview_col:
            st.subheader("Preview")
            st.markdown(item["draft_response"] or "The draft is empty.")
        with review_col:
            _render_review_controls(item)

    with tabs[2]:
        _render_evidence(item)
    if item["request_type"] == "tender":
        with tabs[3]:
            _render_report(item)


def main() -> None:
    st.set_page_config(
        page_title="TechNest Assist - Human review",
        page_icon=str(LOGO_PATH),
        layout="wide",
        initial_sidebar_state="expanded",
    )
    st.title("TechNest Assist")
    st.caption("Support and procurement review workspace")

    if "review_items" not in st.session_state:
        st.session_state.review_items = []
    if "workspace_view" not in st.session_state:
        st.session_state.workspace_view = "Review queue"
    if "dark_mode" not in st.session_state:
        st.session_state.dark_mode = True

    st.markdown(
        _theme_stylesheet(st.session_state.dark_mode),
        unsafe_allow_html=True,
    )
    with st.sidebar:
        with st.container(key="sidebar-layout"):
            st.image(str(LOGO_PATH), width=64, caption="TechNest Assist")
            st.caption("Internal review only - no email or report distribution")
            with st.container(key="sidebar-theme-card"):
                label_column, toggle_column = st.columns(
                    [4, 1], vertical_alignment="center"
                )
                label_column.markdown("**Dark/Light Mode**")
                toggle_column.toggle(
                    "Dark/Light Mode", key="dark_mode", label_visibility="collapsed"
                )

    if st.session_state.workspace_view == "Request detail":
        selected_id = st.session_state.get("selected_item_id")
        item = next(
            (
                entry
                for entry in st.session_state.review_items
                if entry["id"] == selected_id
            ),
            None,
        )
        if item is None:
            st.info("Select a request from the review queue to inspect its details.")
            st.session_state.workspace_view = "Review queue"
            return
        _render_detail(item)
    else:
        _render_queue(st.session_state.review_items)


if __name__ == "__main__":
    main()
