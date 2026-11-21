"""Prueba de humo del dashboard (Streamlit AppTest)."""
from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / "app.py")


def test_dashboard_runs_and_reruns():
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception
    assert "result" in at.session_state
    # Cambiar un parámetro avisa hasta pulsar Simular
    at.sidebar.number_input[0].set_value(200.0).run()
    assert any("Simular" in i.value for i in at.info)
    at.sidebar.button[0].click().run()
    assert not at.exception
    assert not at.info
    assert at.session_state["cfg_run"].params.capacity_gb == 200.0
