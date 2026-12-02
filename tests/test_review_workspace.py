import re
from pathlib import Path

import agent_orchestration
import app as app_module
import pytest
from streamlit.testing.v1 import AppTest

from app import (
    REQUIREMENT_STATUS_MARKERS,
    UNVERIFIED_STATUS_MARKER,
    _theme_stylesheet,
    create_review_item,
    existing_report_path,
    filter_queue,
    record_review_decision,
    save_draft,
)


@pytest.fixture
def review_item():
    return create_review_item(
        "Review tender 1 requirements",
        {
            "request_type": "tender",
            "agent": "tender_agent",
            "response": "Tender review prepared.",
            "draft_response": "Generated draft",
            "llm_provider": "groq",
            "result": {
                "source": "tender_analysis",
                "requirements": [{"requirement_number": 1, "status": "Yes"}],
            },
            "review_status": "pending_review",
        },
        item_id="request-1",
    )


def test_create_review_item_starts_pending_with_distinct_generated_draft(review_item):
    assert review_item["review_state"] == "pending_review"
    assert review_item["draft_response"] == "Generated draft"
    assert review_item["generated_draft_response"] == "Generated draft"
    assert review_item["llm_provider"] == "groq"
    assert review_item["draft_edited"] is False


def test_tender_requirement_status_markers_are_color_coded_with_neutral_fallback():
    assert REQUIREMENT_STATUS_MARKERS == {
        "Yes": "🟢",
        "Partly": "🟡",
        "No": "🔴",
    }
    assert UNVERIFIED_STATUS_MARKER == "⚪"


def test_editing_draft_does_not_change_generated_response_or_evidence(review_item):
    original_response = review_item["response"]
    original_evidence = review_item["result"]

    save_draft(review_item, "Reviewer-edited text")

    assert review_item["draft_response"] == "Reviewer-edited text"
    assert review_item["draft_edited"] is True
    assert review_item["generated_draft_response"] == "Generated draft"
    assert review_item["response"] == original_response
    assert review_item["result"] is original_evidence


def test_approve_and_reject_are_explicit_session_state_transitions(review_item):
    record_review_decision(review_item, "approved")
    assert review_item["review_state"] == "approved"

    rejected = create_review_item(
        "Check warranty policy",
        {"review_status": "pending_review", "draft_response": "Draft"},
    )
    record_review_decision(rejected, "rejected")
    assert rejected["review_state"] == "rejected"


def test_decision_cannot_be_repeated_or_conflicted(review_item):
    record_review_decision(review_item, "rejected")

    with pytest.raises(ValueError, match="Only pending requests"):
        record_review_decision(review_item, "approved")

    with pytest.raises(ValueError, match="Only pending requests"):
        record_review_decision(review_item, "rejected")


def test_invalid_decision_and_non_text_draft_are_rejected(review_item):
    with pytest.raises(ValueError, match="Decision must be approved or rejected"):
        record_review_decision(review_item, "sent")

    with pytest.raises(ValueError, match="Draft response must be text"):
        save_draft(review_item, None)


def test_queue_filters_real_fields_and_empty_results_are_empty(review_item):
    policy_item = create_review_item(
        "What is the warranty policy?",
        {
            "request_type": "company",
            "response": "See warranty_policy.docx",
            "review_status": "pending_review",
        },
        item_id="request-2",
    )
    items = [review_item, policy_item]

    assert filter_queue(items, query="TENDER") == [review_item]
    assert filter_queue(items, query="warranty_policy") == [policy_item]
    assert filter_queue(items, request_type="company") == [policy_item]
    assert filter_queue(items, review_state="approved") == []
    assert filter_queue([], query="anything") == []


def test_report_is_available_only_when_report_file_exists_and_no_write_error(
    review_item, tmp_path, monkeypatch
):
    import app

    report = tmp_path / "tender_1_analysis.xlsx"
    report.write_bytes(b"workbook")
    monkeypatch.setattr(app, "PROJECT_ROOT", tmp_path)
    review_item["result"]["report_path"] = report.name

    assert existing_report_path(review_item) == report

    review_item["result"]["report_error"] = "write failed"
    assert existing_report_path(review_item) is None


def test_report_outside_project_root_is_never_exposed(
    review_item, tmp_path, monkeypatch
):
    import app

    root = tmp_path / "project"
    outside = tmp_path / "outside.xlsx"
    root.mkdir()
    outside.write_bytes(b"not a report")
    monkeypatch.setattr(app, "PROJECT_ROOT", root)
    review_item["result"]["report_path"] = str(outside)

    assert existing_report_path(review_item) is None


def test_empty_streamlit_queue_is_explicit_and_contains_no_fixtures():
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    app_test = AppTest.from_file(str(app_path)).run()
    app_test.toggle(key="dark_mode").set_value(False).run()

    assert not app_test.exception
    assert app_test.session_state["dark_mode"] is False
    assert any(toggle.label == "Dark/Light Mode" for toggle in app_test.toggle)
    stylesheet = next(
        element.value
        for element in app_test.markdown
        if '[data-testid="stAlertContainer"]' in element.value
    )
    assert "--text-color: #10212C" in stylesheet
    assert '[class*="st-key-sidebar-layout"]' in stylesheet
    assert '[class*="st-key-sidebar-theme-card"]' in stylesheet
    assert ':has(> [class*="st-key-sidebar-theme-card"])' in stylesheet
    assert (
        '[data-testid="stSidebarUserContent"] { padding-bottom: 1rem; }' in stylesheet
    )
    assert "margin-bottom: 0;" in stylesheet
    assert "line-height: 1.2" in stylesheet
    assert "min-height: calc(100vh - 6rem)" in stylesheet
    assert '[data-testid^="stAlertContent"]' in stylesheet
    assert any("queue is empty" in item.value.casefold() for item in app_test.info)
    assert not app_test.session_state["review_items"]


def test_request_starter_populates_the_intake_field():
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    app_test = AppTest.from_file(str(app_path)).run()

    next(
        button for button in app_test.button if button.label == "Product lookup"
    ).click().run()

    assert not app_test.exception
    assert (
        app_test.text_area(key="request_message").value
        == "Is product TN-LAP-0001 in stock?"
    )
    assert not app_test.session_state["review_items"]


def test_streamlit_shows_submission_failure_without_creating_item(monkeypatch):
    def fail_request(message):
        raise RuntimeError("policy service unavailable")

    monkeypatch.setattr(agent_orchestration, "route_request", fail_request)
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    app_test = AppTest.from_file(str(app_path)).run()
    app_test.text_area(key="request_message").set_value("What is the warranty policy?")
    next(
        button for button in app_test.button if button.label == "Analyze request"
    ).click().run()

    assert not app_test.exception
    assert any(
        "could not be analyzed" in item.value.casefold() for item in app_test.error
    )
    assert not app_test.session_state["review_items"]
    assert (
        app_test.text_area(key="request_message").value
        == "What is the warranty policy?"
    )


def test_tender_detail_and_confirmed_decision_are_session_only(monkeypatch):
    calls = []

    def route_request(message):
        calls.append(message)
        return {
            "request_type": "tender",
            "agent": "tender_agent",
            "response": "Tender analysis prepared; pending human review.",
            "draft_response": "Generated draft response.",
            "result": {
                "source": "tender_analysis",
                "review_status": "pending_review",
                "requirements": [
                    {
                        "requirement_number": 1,
                        "requirement_text": "TN-LAP-0001 must be ISO-certified.",
                        "product_code": "TN-LAP-0001",
                        "status": "Partly",
                        "evidence": ["ISO certificate is listed."],
                        "sources": ["tender_1.pdf, page 1", "certificates.xlsx"],
                        "result_source": "tender_analysis",
                    }
                ],
            },
            "review_status": "pending_review",
        }

    monkeypatch.setattr(agent_orchestration, "route_request", route_request)
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    app_test = AppTest.from_file(str(app_path)).run()
    app_test.toggle(key="dark_mode").set_value(False).run()
    app_test.text_area(key="request_message").set_value("Review tender 1 requirements")
    next(
        button for button in app_test.button if button.label == "Analyze request"
    ).click().run()

    assert not app_test.exception
    assert app_test.session_state["review_items"][0]["review_state"] == "pending_review"
    stylesheet = next(
        element.value
        for element in app_test.markdown
        if '[class*="st-key-review-card-"]' in element.value
    )
    assert "--background-color: #F4F7F8" in stylesheet
    assert (
        '[data-testid="stFormSubmitButton"] button:not([kind="primary"])' in stylesheet
    )
    overview_tab = next(tab for tab in app_test.tabs if tab.label == "Overview")
    assert any(
        "pending human review" in item.value.casefold() for item in overview_tab.warning
    )
    evidence_tab = next(tab for tab in app_test.tabs if tab.label == "Evidence")
    assert any(
        expander.label.startswith("🟡 Requirement 1 · Partly")
        for expander in evidence_tab.expander
    )
    assert any("ISO certificate is listed." in item.value for item in evidence_tab.text)
    assert any("certificates.xlsx" in item.value for item in evidence_tab.text)
    report_tab = next(tab for tab in app_test.tabs if tab.label == "Tender report")
    assert any(
        "No existing report is available" in item.value for item in report_tab.info
    )

    next(
        button for button in app_test.button if button.label == "Approve review"
    ).click().run()
    next(button for button in app_test.button if button.label == "Cancel").click().run()

    assert not app_test.exception
    assert app_test.session_state["review_items"][0]["review_state"] == "pending_review"
    assert "pending_decision" not in app_test.session_state

    next(
        button for button in app_test.button if button.label == "Approve review"
    ).click().run()
    next(
        button for button in app_test.button if button.label == "Confirm Approved"
    ).click().run()

    assert not app_test.exception
    assert app_test.session_state["review_items"][0]["review_state"] == "approved"
    assert calls == ["Review tender 1 requirements"]
    overview_tab = next(tab for tab in app_test.tabs if tab.label == "Overview")
    assert any(
        "generated as pending review" in item.value for item in overview_tab.info
    )


def test_product_validation_failure_detail_is_shown_in_review_workspace(monkeypatch):
    def route_request(message):
        return {
            "request_type": "product",
            "agent": "sql_agent",
            "response": "TN-LAP-0001 is in stock; stock quantity is 36.",
            "llm_error": "ProductAnswerValidationError",
            "llm_error_details": "The draft says TN-LAP-0001 is out of stock, but the catalog lists 36 units.",
            "llm_provider": "groq",
        }

    monkeypatch.setattr(agent_orchestration, "route_request", route_request)
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    app_test = AppTest.from_file(str(app_path)).run()
    app_test.text_area(key="request_message").set_value("Is TN-LAP-0001 in stock?")
    next(
        button for button in app_test.button if button.label == "Analyze request"
    ).click().run()

    assert not app_test.exception
    assert app_test.session_state["review_items"][0]["llm_error_details"].startswith(
        "The draft says TN-LAP-0001 is out of stock"
    )
    overview_tab = next(tab for tab in app_test.tabs if tab.label == "Overview")
    assert any(
        "could not be used" in item.value and "lists 36 units" in item.value
        for item in overview_tab.warning
    )


def test_request_and_response_markdown_is_rendered(monkeypatch):
    def route_request(message):
        return {
            "request_type": "unsupported",
            "response": "Please **review** this carefully.",
            "draft_response": "Generated draft",
            "review_status": "pending_review",
        }

    monkeypatch.setattr(agent_orchestration, "route_request", route_request)
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    app_test = AppTest.from_file(str(app_path)).run()
    app_test.text_area(key="request_message").set_value(
        "Please **check** this request."
    )
    next(
        button for button in app_test.button if button.label == "Analyze request"
    ).click().run()

    assert not app_test.exception
    overview_tab = next(tab for tab in app_test.tabs if tab.label == "Overview")
    assert any("**check**" in element.value for element in overview_tab.markdown)
    assert any("**review**" in element.value for element in overview_tab.markdown)
    assert not any("**check**" in element.value for element in overview_tab.text)
    assert not any("**review**" in element.value for element in overview_tab.text)


def test_editable_draft_has_a_rendered_markdown_preview(monkeypatch):
    def route_request(message):
        return {
            "request_type": "unsupported",
            "response": "Please review this request.",
            "draft_response": "Generated draft",
            "review_status": "pending_review",
        }

    monkeypatch.setattr(agent_orchestration, "route_request", route_request)
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    app_test = AppTest.from_file(str(app_path)).run()
    app_test.text_area(key="request_message").set_value("Check this request")
    next(
        button for button in app_test.button if button.label == "Analyze request"
    ).click().run()
    draft_key = f"draft_text_{app_test.session_state['review_items'][0]['id']}"
    app_test.text_area(key=draft_key).set_value("A **bold** draft update.")
    next(
        button for button in app_test.button if button.label == "Save draft edit"
    ).click().run()

    assert not app_test.exception
    assert app_test.session_state["review_items"][0]["draft_edited"] is True
    draft_tab = next(tab for tab in app_test.tabs if tab.label == "Draft & review")
    assert any("**bold**" in element.value for element in draft_tab.markdown)
    assert any("Edited draft" in element.value for element in draft_tab.caption)


def test_analysis_uses_animated_asset_and_light_base_theme():
    import tomllib

    workspace = Path(__file__).resolve().parents[1]
    animation = workspace / "assets" / "technest_animation.svg"
    config = tomllib.loads((workspace / ".streamlit" / "config.toml").read_text())
    theme = config["theme"]
    light_palette = dict(
        re.findall(r"--([\w-]+):\s*(#[0-9A-Fa-f]{6})", _theme_stylesheet(False))
    )

    assert "animation: logo-spin" in animation.read_text()
    assert "prefers-reduced-motion: reduce" in animation.read_text()
    assert theme["base"] == "light"
    assert theme["primaryColor"] == light_palette["primary-color"]
    assert theme["backgroundColor"] == light_palette["background-color"]
    assert (
        theme["secondaryBackgroundColor"] == light_palette["secondary-background-color"]
    )
    assert theme["textColor"] == light_palette["text-color"]
    assert "THINKING_ANIMATION_PATH" in (workspace / "app.py").read_text()


def test_theme_text_colors_meet_wcag_aa_contrast_in_both_modes():
    def luminance(color):
        channels = [int(color[index : index + 2], 16) / 255 for index in (1, 3, 5)]
        linear = [
            (
                channel / 12.92
                if channel <= 0.04045
                else ((channel + 0.055) / 1.055) ** 2.4
            )
            for channel in channels
        ]
        return sum(
            weight * channel
            for weight, channel in zip((0.2126, 0.7152, 0.0722), linear)
        )

    def contrast_ratio(first, second):
        lighter, darker = sorted((luminance(first), luminance(second)), reverse=True)
        return (lighter + 0.05) / (darker + 0.05)

    text_pairs = (
        ("text-color", "background-color"),
        ("text-color", "surface-color"),
        ("muted-color", "background-color"),
        ("background-color", "primary-color"),
        ("alert-info-text", "alert-info-background"),
        ("alert-success-text", "alert-success-background"),
        ("alert-warning-text", "alert-warning-background"),
        ("alert-error-text", "alert-error-background"),
    )
    for dark_mode in (True, False):
        stylesheet = _theme_stylesheet(dark_mode)
        palette = dict(re.findall(r"--([\w-]+):\s*(#[0-9A-Fa-f]{6})", stylesheet))
        for foreground, background in text_pairs:
            ratio = contrast_ratio(palette[foreground], palette[background])
            assert ratio >= 4.5, (
                f"{foreground} on {background} is only {ratio:.2f}:1 "
                f"in {'dark' if dark_mode else 'light'} mode"
            )


def test_sidebar_theme_toggle_switches_complete_theme_palette():
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    app_test = AppTest.from_file(str(app_path)).run()

    assert app_test.session_state["dark_mode"] is True
    dark_stylesheet = _theme_stylesheet(True)
    assert "--background-color: #07111D" in dark_stylesheet
    assert "color-scheme: dark" in dark_stylesheet
    app_test.toggle(key="dark_mode").set_value(False).run()

    assert not app_test.exception
    assert app_test.session_state["dark_mode"] is False
    stylesheet = next(
        element.value
        for element in app_test.markdown
        if '[data-testid="stSidebar"] > div:first-child' in element.value
    )
    assert "--background-color: #F4F7F8" in stylesheet
    assert "color-scheme: light" in stylesheet
    assert '[data-testid="stSidebar"] > div:first-child' in stylesheet
    assert '[data-testid="stExpander"] summary' in stylesheet
    assert 'button[kind="secondary"]' in stylesheet
    assert '[data-testid="stTextArea"] textarea' in stylesheet
    assert '[data-testid="stWidgetLabel"] *' in stylesheet
    assert "opacity: 1;" in stylesheet
    assert '[data-testid^="stAlertContent"]' in stylesheet
    assert '[data-testid="stAlertContentInfo"]' in stylesheet
    assert '[data-testid="stAlertContentWarning"]' in stylesheet
    assert (
        '[data-testid="stAlertContainer"]:has([data-testid="stAlertContentInfo"])'
        in stylesheet
    )
    assert (
        '[data-testid="stAlertContainer"]:has([data-testid="stAlertContentSuccess"])'
        in stylesheet
    )
    assert (
        '[data-testid="stAlertContainer"]:has([data-testid="stAlertContentWarning"])'
        in stylesheet
    )
    assert (
        '[data-testid="stAlertContainer"]:has([data-testid="stAlertContentError"])'
        in stylesheet
    )
    assert (
        '[data-testid^="stAlertContent"] {\n        background: transparent;'
        in stylesheet
    )
    assert "--alert-info-background: #EAF2F8" in stylesheet
    assert "--alert-warning-text: #644A0B" in stylesheet
    assert '[role="listbox"]' in stylesheet
    assert '[role="option"]' in stylesheet
    assert '[data-testid="stSelectbox"] [role="combobox"]' in stylesheet
    assert '[data-testid="stSelectbox"] [role="group"]' in stylesheet
    assert '[data-testid="stSelectbox"] button[aria-label="Open"]' in stylesheet
    assert (
        '[data-testid="stFormSubmitButton"] button:not([kind="primary"])' in stylesheet
    )
    assert '[class*="st-key-review-card-"]' in stylesheet
    assert '[data-testid="stTabs"] [role="tab"] *' in stylesheet
    assert '[data-testid="stTabs"] [role="tab"][aria-selected="true"] *' in stylesheet
    assert '[data-testid="stText"] *' in stylesheet
    assert '[data-testid="stMetric"]' in stylesheet
    assert "@media (max-width: 720px)" in stylesheet
    assert "@media (prefers-reduced-motion: no-preference)" in stylesheet
    assert '[data-testid="stSelectbox"] button[kind=' not in stylesheet
    assert '[data-testid="stSidebar"] img { filter: none; }' in stylesheet

    app_test.toggle(key="dark_mode").set_value(True).run()
    dark_stylesheet = next(
        element.value
        for element in app_test.markdown
        if '[data-testid="stSidebar"] > div:first-child' in element.value
    )
    assert "--background-color: #07111D" in dark_stylesheet
    assert "color-scheme: dark" in dark_stylesheet
    assert "filter: brightness(0) invert(1)" in dark_stylesheet


def test_workspace_review_decision_records_session_metric(monkeypatch):
    recorded = []
    monkeypatch.setattr(
        app_module,
        "record_review_metric",
        lambda decision: recorded.append(decision),
    )
    item = {
        "review_state": "pending_review",
    }

    record_review_decision(item, "approved")

    assert item["review_state"] == "approved"
    assert recorded == ["approved"]


def test_workspace_has_no_mail_or_distribution_actions():
    source = Path(__file__).resolve().parents[1].joinpath("app.py").read_text()

    assert "send_email" not in source
    assert "gmail" not in source.casefold()
    assert "distribute_report" not in source
