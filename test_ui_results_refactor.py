import sys
from types import SimpleNamespace

import pytest
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

from kasp.ui.main_window import KaspMainWindow
from kasp.ui.design_results_workflow import DesignResultsPresenter


@pytest.fixture(scope="module")
def app():
    qt_app = QApplication.instance()
    if qt_app is None:
        qt_app = QApplication(sys.argv)
    return qt_app


def test_main_window_results_methods_delegate_to_presenters(app, monkeypatch):
    window = KaspMainWindow()
    calls = []

    try:
        monkeypatch.setattr(
            window.design_results_presenter,
            "apply_results",
            lambda results, selected_units: calls.append(("apply_results", results, selected_units)),
        )
        monkeypatch.setattr(
            window.design_results_presenter,
            "update_single_result_unit",
            lambda key, unit: calls.append(("update_single_result_unit", key, unit)),
        )
        monkeypatch.setattr(
            window.design_results_presenter,
            "populate_turbine_table",
            lambda selected_units: calls.append(("populate_turbine_table", selected_units)),
        )
        monkeypatch.setattr(
            window.design_results_presenter,
            "populate_detailed_tables",
            lambda results: calls.append(("populate_detailed_tables", results)),
        )
        monkeypatch.setattr(
            window.design_results_presenter,
            "refresh_current_graph",
            lambda: calls.append(("refresh_current_graph",)),
        )
        monkeypatch.setattr(
            window.design_results_presenter,
            "apply_selected_turbine_selection",
            lambda selected_rows, selected_units: calls.append(
                ("apply_selected_turbine_selection", selected_rows, selected_units)
            ),
        )
        monkeypatch.setattr(
            window.design_results_presenter,
            "serialize_selected_units",
            lambda selected_units: calls.append(("serialize_selected_units", selected_units)) or [{"unit": "GT"}],
        )
        monkeypatch.setattr(
            window.graph_workflow,
            "save_current_graph",
            lambda fmt="png": calls.append(("save_current_graph",)),
        )

        window._update_results_ui({"compression_ratio": 1.5}, [])
        window._update_single_result_unit("power_unit_kw", "MW")
        window._populate_turbine_table([])
        window._populate_detailed_tables({"compression_ratio": 1.5})
        window.on_turbine_selection_changed()
        window.refresh_current_graph()
        window.save_current_graph()
        serialized_units = window._serialize_selected_units([{"unit": "GT"}])
    finally:
        window.close()

    assert ("apply_results", {"compression_ratio": 1.5}, []) in calls
    assert ("update_single_result_unit", "power_unit_kw", "MW") in calls
    assert ("populate_turbine_table", []) in calls
    assert ("populate_detailed_tables", {"compression_ratio": 1.5}) in calls
    assert any(call[0] == "apply_selected_turbine_selection" for call in calls)
    assert ("refresh_current_graph",) in calls
    assert ("save_current_graph",) in calls
    assert ("serialize_selected_units", [{"unit": "GT"}]) in calls
    assert serialized_units == [{"unit": "GT"}]


def test_refresh_current_graph_readds_canvas_and_draws(app):
    graph_widget = QWidget()
    graph_layout = QVBoxLayout(graph_widget)
    default_label = QLabel("default")
    graph_layout.addWidget(default_label)

    class DummyCanvas(QLabel):
        def __init__(self):
            super().__init__("canvas")
            self.drawn = False

        def draw_idle(self):
            self.drawn = True

    canvas = DummyCanvas()
    window = SimpleNamespace(
        graph_combo=SimpleNamespace(currentText=lambda: "T-s Diyagramı"),
        graph_layout=graph_layout,
        graph_widget=graph_widget,
        default_graph_label=default_label,
        last_design_results_raw={"ok": True},
    )
    presenter = DesignResultsPresenter(
        window,
        engine=None,
        graph_manager=SimpleNamespace(current_graphs={"ts_diagram": canvas}),
    )

    presenter.refresh_current_graph()

    assert graph_layout.indexOf(canvas) >= 0
    assert canvas.drawn is True
    assert default_label.isVisible() is False


def test_matplotlib_qt_backend_is_available_for_graphs():
    from kasp.utils import graphs

    assert graphs.MATPLOTLIB_LOADED is True
    assert graphs.FigureCanvas.__name__ == "FigureCanvasQTAgg"


def test_design_warnings_are_shown_when_the_calculation_finishes(app, monkeypatch):
    from kasp.ui.i18n_qt import apply_window_language
    from kasp.utils.workers import CalculationWorker
    from test_engine_review_turbine_field import CATALOG, DESIGN

    window = KaspMainWindow()
    try:
        logs = []
        monkeypatch.setattr(window.window_actions, "append_log", logs.append)
        monkeypatch.setattr(window.design_results_presenter, "_start_graph_generation", lambda *args: None)
        controller = window.design_calculation_workflow

        def calculate(ambient_temp):
            logs.clear()
            inputs = {
                **DESIGN, "p_in": 20.0, "flow": 40.0, "ambient_temp": ambient_temp,
                "eos_method": "pr", "method": DESIGN["calc_method"],
            }
            outcome = []
            worker = CalculationWorker(window.engine, inputs, CATALOG)
            worker.finished.connect(lambda *args: outcome.append(args))
            worker.error.connect(pytest.fail)
            worker.run()
            controller.active_inputs = inputs
            controller.calculation_finished(*outcome[0])
            return outcome[0][0]["warnings"]

        warnings = calculate(-20.0)
        assert any("aralığı dışında" in w for w in warnings)
        assert not window.warnings_info_group.isHidden()
        panel = window.design_splitter.widget(1)
        assert panel.horizontalScrollBarPolicy() != Qt.ScrollBarAlwaysOff  # the panel can be wider than its view
        assert all(w in window.warnings_info_label.text() for w in warnings)
        assert [m for m in logs if m.startswith("[WARNING]")] == [f"[WARNING] {w}" for w in warnings]
        assert f"{len(warnings)} uyarı" in window.statusBar().currentMessage()
        apply_window_language(window)  # a language refresh must not blank the panel
        assert "aralığı dışında" in window.warnings_info_label.text()

        window.clear_results_ui()
        assert window.warnings_info_group.isHidden()

        calculate(-20.0)
        assert calculate(15.0) == []
        assert window.warnings_info_group.isHidden()
        assert not any(m.startswith("[WARNING]") for m in logs)
        assert "uyarı" not in window.statusBar().currentMessage()
    finally:
        window.close()


def test_performance_panel_shows_the_verdict(app):
    from test_engine_review_turbine_field import _raw

    window = KaspMainWindow()
    try:
        controller = window.performance_workflow
        controller._on_perf_results(_raw(window.engine, 75.0, 74.0), {}, "kg/s")
        assert window.perf_res_status.text() == "REFERANS YOK"
        controller.results_presenter.clear()
        assert window.perf_res_status.text() == "—"
    finally:
        window.close()
