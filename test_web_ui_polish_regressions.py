"""Regression tests for KASP Web UI 4-phase improvements (Phases 1-4)."""

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent


def test_charts_view_binds_listeners_after_innerhtml_and_responsive_grid():
    src = (REPO_ROOT / "kasp/web/src/components/chartsView.js").read_text(encoding="utf-8")
    inner_pos = src.index("container.innerHTML = `")
    reset_pos = src.index('#btn-charts-reset-zoom")?.addEventListener')
    png_pos = src.index('#btn-charts-download-png")?.addEventListener')
    assert reset_pos > inner_pos, "#btn-charts-reset-zoom listener must be bound after container.innerHTML"
    assert png_pos > inner_pos, "#btn-charts-download-png listener must be bound after container.innerHTML"
    assert "minmax(min(100%, 420px), 1fr)" in src


def test_engineering_theme_is_default_and_required_css_classes_exist():
    html = (REPO_ROOT / "kasp/web/index.html").read_text(encoding="utf-8")
    ui_store = (REPO_ROOT / "kasp/web/src/store/uiStore.js").read_text(encoding="utf-8")
    tokens_css = (REPO_ROOT / "kasp/web/css/tokens.css").read_text(encoding="utf-8")
    comp_css = (REPO_ROOT / "kasp/web/css/components.css").read_text(encoding="utf-8")
    station_js = (REPO_ROOT / "kasp/web/src/components/stationTab.js").read_text(encoding="utf-8")

    assert 'data-theme="engineering"' in html
    assert 'localStorage.getItem("kasp_theme") || "engineering"' in ui_store
    assert '[data-theme="engineering"]' in tokens_css
    assert "tabular-nums" in comp_css

    for cls in (
        ".btn-warning",
        ".btn-secondary",
        ".badge-secondary",
        ".btn-primary.is-stale",
        ".text-primary",
        ".text-danger",
        ".text-success",
        ".kasp-dropdown",
        ".summary-kpi-card",
        ".status-banner",
    ):
        assert cls in comp_css, f"Missing CSS class {cls} in components.css"

    assert "inset 3px 0 0" not in comp_css
    assert "border-left: 3px solid" not in station_js


def test_station_3d_and_teardown_phase5_polish():
    station_js = (REPO_ROOT / "kasp/web/src/components/stationTab.js").read_text(encoding="utf-8")
    s3d_js = (REPO_ROOT / "kasp/web/src/components/station3dView.js").read_text(encoding="utf-8")
    teardown_js = (REPO_ROOT / "kasp/web/src/components/equipmentTeardown.js").read_text(encoding="utf-8")

    assert 'background: #7aa0dc' not in station_js
    assert 'id="btn-mode-3d" aria-pressed=' in station_js
    assert 'overflow-x: auto;' in station_js
    assert 'let isParamsPanelOpen = false;' in station_js
    assert 'let isAdvancedParamsOpen = false;' in station_js
    assert 'isAdvancedOpen ? "open" : ""' in station_js
    assert 'class="station-params-core-grid"' in station_js
    assert 'class="station-advanced-details"' in station_js
    assert 'id="select-param-common-header"' in station_js
    assert 'common_header_pipe_size' in station_js

    assert '#7c3aed' not in s3d_js
    assert '#c084fc' not in s3d_js
    assert 'role="toolbar"' in s3d_js

    assert 'id="kt-explode-pct"' in teardown_js
    assert 'uiIcon(' in teardown_js


def test_header_selective_dom_and_accessible_sidebar_and_modals():
    header_js = (REPO_ROOT / "kasp/web/src/components/header.js").read_text(encoding="utf-8")
    sidebar_js = (REPO_ROOT / "kasp/web/src/components/designSidebar.js").read_text(encoding="utf-8")
    main_js = (REPO_ROOT / "kasp/web/src/main.js").read_text(encoding="utf-8")

    assert "let isBuilt = false;" in header_js
    assert 'id="btn-export-menu"' in header_js
    for req_id in (
        "btn-save-project",
        "btn-export-kasp",
        "btn-export-json",
        "file-import-kasp",
        "btn-pdf-export",
        "btn-module-excel",
        "btn-handbook",
        "btn-equipment-catalog",
        "btn-project-history",
        "theme-selector",
        "btn-toggle-lang",
        "btn-shortcuts-help",
        "btn-update-manager",
        "unsaved-indicator",
        "project-title-input",
    ):
        assert req_id in header_js, f"Missing required header ID: {req_id}"

    assert '<button type="button" class="step-header"' in sidebar_js
    assert "aria-expanded=" in sidebar_js
    assert "trapTabWithin" in main_js
    assert 'role="tabpanel"' in main_js


def test_locales_tr_and_en_key_parity():
    src = (REPO_ROOT / "kasp/web/src/i18n/locales.js").read_text(encoding="utf-8")
    tr_block = src.split("tr: {", 1)[1].split("  },\n  en: {", 1)[0]
    en_block = src.split("  en: {", 1)[1].split("  },\n};", 1)[0]

    tr_keys = set(re.findall(r"^\s*([a-zA-Z0-9_]+):", tr_block, re.MULTILINE))
    en_keys = set(re.findall(r"^\s*([a-zA-Z0-9_]+):", en_block, re.MULTILINE))

    missing_in_en = sorted(tr_keys - en_keys)
    missing_in_tr = sorted(en_keys - tr_keys)
    assert not missing_in_en, f"Keys missing in EN: {missing_in_en}"
    assert not missing_in_tr, f"Keys missing in TR: {missing_in_tr}"
    for key in ("tab_station", "btn_export_menu", "theme_engineering", "results_waiting_cta", "logs_title"):
        assert key in tr_keys


def test_web_ui_version_strings_consistent():
    handbook_js = (REPO_ROOT / "kasp/web/src/components/handbookModal.js").read_text(encoding="utf-8")
    index_html = (REPO_ROOT / "kasp/web/index.html").read_text(encoding="utf-8")
    header_js = (REPO_ROOT / "kasp/web/src/components/header.js").read_text(encoding="utf-8")

    assert "KASP v4.1" not in handbook_js
    assert "updateStore" in handbook_js
    assert "?v=4.1.6" not in index_html
    assert "?v=4.2.1" in index_html
    assert ">v4.2.1-web<" in header_js


def test_station_2d_toolbar_docked_and_card_grids():
    station_js = (REPO_ROOT / "kasp/web/src/components/stationTab.js").read_text(encoding="utf-8")
    comp_css = (REPO_ROOT / "kasp/web/css/components.css").read_text(encoding="utf-8")

    for cls in (
        ".station-2d-toolbar",
        ".station-2d-stage",
        ".station-card-fields-grid",
        ".station-card-inline-pair",
    ):
        assert cls in comp_css, f"Missing CSS class {cls} in components.css"

    assert 'class="station-2d-toolbar" role="toolbar"' in station_js
    assert 'class="station-2d-stage"' in station_js
    assert 'class="station-2d-toolbar" style="position: absolute; top: 10px; right: 10px;' not in station_js
    assert 'class="station-card-fields-grid"' in station_js
    assert 'grid-template-columns: repeat(3, 1fr)' not in station_js
    assert "⛶ " not in station_js
    assert 'uiIcon("minimize", 12)' in station_js
