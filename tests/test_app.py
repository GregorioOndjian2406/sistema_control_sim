"""Prueba de humo del dashboard (Streamlit AppTest)."""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / "app.py")


def test_dashboard_runs_and_reruns():
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception
    assert "result" in at.session_state
    # En pausa en t = 0 un cambio vuelve a simular desde el principio, sin pulsar Simular
    at.number_input(key="capacity").set_value(200.0).run()
    assert not at.exception
    assert at.session_state["cfg_run"].params.capacity_gb == 200.0
    assert at.session_state["changes"] == []
    at.sidebar.button[0].click().run()
    assert not at.exception
    assert at.session_state["cfg_run"].params.capacity_gb == 200.0


def test_change_while_paused_applies_from_cursor_and_undo():
    at = AppTest.from_file(APP, default_timeout=60).run()
    before = at.session_state["result"].timeseries.copy()
    at.slider(key="cursor_min").set_value(600).run()
    at.number_input(key="volume").set_value(0.05).run()
    assert not at.exception
    changes = at.session_state["changes"]
    assert len(changes) == 1 and changes[0]["t_s"] == 600 * 60
    assert "Volúmenes/BD" in changes[0]["label"]
    assert at.session_state["cursor_min"] == 600  # sigue en el mismo instante
    after = at.session_state["result"].timeseries
    i = 600 * 60
    assert (after["usage_pct"].iloc[:i] == before["usage_pct"].iloc[:i]).all()  # el pasado no cambia
    assert after["disturbance_gb"].iloc[i:].sum() > before["disturbance_gb"].iloc[i:].sum()
    assert (at.session_state["result"].events["tipo"] == "cambio de configuración").any()
    # Segundo cambio más tarde: se acumula
    at.slider(key="cursor_min").set_value(1200).run()
    at.slider(key="threshold").set_value(70.0).run()
    assert len(at.session_state["changes"]) == 2
    ts = at.session_state["result"].timeseries
    assert ts["theta_pct"].iloc[1200 * 60 + 1] == 70.0 and ts["theta_pct"].iloc[1200 * 60 - 1] == 80.0
    # Deshacer: quita el último y restaura la barra lateral
    next(b for b in at.button if b.label.startswith("↩")).click().run()
    assert not at.exception
    assert len(at.session_state["changes"]) == 1
    assert at.session_state["threshold"] == 80.0
    assert at.session_state["result"].timeseries["theta_pct"].max() == 80.0
    # Un cambio en un instante anterior descarta los posteriores
    at.slider(key="cursor_min").set_value(300).run()
    at.slider(key="prune_eff").set_value(50).run()
    assert [c["t_s"] for c in at.session_state["changes"]] == [300 * 60]


def test_change_extends_duration_and_initial_state_info():
    at = AppTest.from_file(APP, default_timeout=60).run()
    at.slider(key="cursor_min").set_value(48 * 60).run()
    at.number_input(key="duration_h").set_value(72).run()
    assert not at.exception
    assert len(at.session_state["result"].timeseries) == 72 * 3600 + 1
    at.slider(key="initial").set_value(50.0).run()
    assert any("estado inicial" in i.value for i in at.info)
    assert len(at.session_state["changes"]) == 1


def test_change_while_playing_waits_for_pause():
    at = AppTest.from_file(APP, default_timeout=60).run()
    at.slider(key="cursor_min").set_value(100).run()
    next(b for b in at.button if "Reproducir" in b.label).click().run()
    at.number_input(key="volume").set_value(0.05).run()
    assert any("Pausa" in i.value for i in at.info)
    assert at.session_state["changes"] == []
    next(b for b in at.button if "Pausa" in b.label).click().run()
    assert len(at.session_state["changes"]) == 1


def test_playback_advances_and_pauses():
    import time

    at = AppTest.from_file(APP, default_timeout=60).run()
    assert at.session_state["cursor_min"] == 0 and not at.session_state["playing"]
    play = next(b for b in at.button if "Reproducir" in b.label)
    play.click().run()
    assert at.session_state["playing"]
    time.sleep(1.0)
    at.run()  # cada ejecución del fragmento avanza el cursor según el tiempo real (1 h/s)
    advanced = at.session_state["cursor_min"]
    assert 50 <= advanced <= 120
    pause = next(b for b in at.button if "Pausa" in b.label)
    pause.click().run()
    assert not at.session_state["playing"]
    time.sleep(0.5)
    at.run()
    assert at.session_state["cursor_min"] == advanced


def test_scrub_slider_and_end_of_run():
    at = AppTest.from_file(APP, default_timeout=60).run()
    end = at.session_state["result"].timeseries["t_s"].iloc[-1] // 60
    at.slider(key="cursor_min").set_value(int(end) - 1).run()
    assert at.session_state["cursor_min"] == end - 1
    assert not at.exception
    # Reproducir a 1 día/s desde casi el final: se detiene al llegar al final
    at.selectbox(key="speed").set_value("1 día/s").run()
    next(b for b in at.button if "Reproducir" in b.label).click().run()
    import time
    time.sleep(0.3)
    at.run()
    assert at.session_state["cursor_min"] == end
    assert not at.session_state["playing"]


def test_slow_motion_around_prune():
    import time

    at = AppTest.from_file(APP, default_timeout=60).run()
    start_s, _ = at.session_state["slow_windows"][0]
    at.slider(key="cursor_min").set_value(int(start_s // 60) - 2).run()
    next(b for b in at.button if "Reproducir" in b.label).click().run()
    time.sleep(0.5)
    at.run()  # a 1 h/s el cursor llega al inicio de la ventana y se detiene ahí
    time.sleep(1.0)
    at.run()
    t = at.session_state["cursor_exact_s"]
    assert start_s <= t <= start_s + 2 * 60  # ~1 min/s, no 1 h/s
    assert any("Cámara lenta" in m.value for m in at.markdown)


def test_counters_and_toasts_during_playback():
    import time

    at = AppTest.from_file(APP, default_timeout=60).run()
    labels = [m.label for m in at.metric]
    assert {"Alertas disparadas", "Prunes ejecutados", "Notificaciones al admin", "Alertas ignoradas"} <= set(labels)
    assert next(m for m in at.metric if m.label == "Prunes ejecutados").value.startswith("0 / ")
    # Reproducir a 1 día/s sin cámara lenta: se pasa por varios prunes y aparecen notificaciones
    at.checkbox(key="slow_on").uncheck().run()
    at.selectbox(key="speed").set_value("1 día/s").run()
    next(b for b in at.button if "Reproducir" in b.label).click().run()
    time.sleep(0.5)
    at.run()
    assert len(at.toast) >= 1
    assert not next(m for m in at.metric if m.label == "Prunes ejecutados").value.startswith("0 / ")
    assert any("Prune ejecutado" in m.value for m in at.markdown)


def test_random_toggle_and_dice():
    at = AppTest.from_file(APP, default_timeout=60).run()
    cfg = at.session_state["cfg_run"]
    assert cfg.params.prune_variability == pytest.approx(0.3)
    assert all(d.variability == pytest.approx(0.3) for d in cfg.disturbances)
    # 🎲: nueva semilla y se vuelve a simular sin pulsar Simular
    next(b for b in at.button if b.label == "🎲").click().run()
    assert at.session_state["cfg_run"].seed == at.session_state["seed"]
    # Desactivar: perturbaciones exactas, pero los GB del prune siguen siendo aleatorios
    next(c for c in at.checkbox if c.label == "Perturbaciones aleatorias").uncheck().run()
    next(b for b in at.button if "Simular" in b.label).click().run()
    cfg = at.session_state["cfg_run"]
    assert cfg.params.prune_variability == pytest.approx(0.3)
    assert all(d.variability == 0 for d in cfg.disturbances)


def test_signal_charts_rendered():
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception
    assert any(s.value == "Señales del lazo" for s in at.subheader)
    assert len(at.get("plotly_chart")) == 7  # uso + 6 señales


def test_regime_banner():
    at = AppTest.from_file(APP, default_timeout=60).run()
    # t = 0: uso inicial 60 %, lejos de 80 ± 5 → transitorio
    assert any("TRANSITORIO" in w.value for w in at.warning)
    ts = at.session_state["result"].timeseries
    t_steady = int(ts.loc[ts["regime"] == 0, "t_s"].iloc[0] // 60) + 1
    at.slider(key="cursor_min").set_value(t_steady).run()
    assert any("ESTACIONARIO" in s.value for s in at.success)


def test_failures_and_admin_controls():
    at = AppTest.from_file(APP, default_timeout=60).run()
    at.checkbox(key="ans_on").check().run()
    at.number_input(key="ans_from").set_value(0).run()
    at.number_input(key="ans_to").set_value(48 * 60).run()
    next(b for b in at.button if "Simular" in b.label).click().run()
    assert not at.exception
    cfg = at.session_state["cfg_run"]
    assert len(cfg.failures) == 1 and cfg.admin_policy.enabled
    res = at.session_state["result"]
    # Ansible caído: no se libera nada, se escala y el admin (liberar 20 GB) actúa
    assert res.metrics["prunes"] == 0
    assert (res.events["tipo"] == "Ansible sin efecto").any()
    assert (res.events["tipo"] == "acción del admin").any()
    assert "Ansible caído" in at.session_state["failures"] and at.session_state["failures"]["Ansible caído"]
    # Cambiar la acción del admin
    at.selectbox(key="admin_action").set_value("Subir el set point").run()
    next(b for b in at.button if "Simular" in b.label).click().run()
    assert at.session_state["cfg_run"].admin_policy.value == 5.0


def test_scenario_presets_fill_sidebar_and_restart():
    from sim import SCENARIOS

    at = AppTest.from_file(APP, default_timeout=60).run()
    at.slider(key="cursor_min").set_value(300).run()
    for sc in SCENARIOS.values():
        at.selectbox(key="scenario").set_value(sc.name).run()
        assert not at.exception
        cfg = at.session_state["cfg_run"]
        assert at.session_state["changes"] == [] and at.session_state["cursor_min"] == 0  # empieza de cero
        assert cfg.params.duration_s == sc.duration_h * 3600
        assert cfg.params.initial_pct == sc.initial_pct
        assert cfg.failures == sc.failures
        assert cfg.admin_policy == sc.admin_policy
        assert at.session_state["deploy_gb"] == sc.profile.deploy_gb
        assert any(sc.description[:30] in i.value for i in at.info)
    # El escenario 2 no dispara nunca: los temporales se borran antes del periodo pending
    at.selectbox(key="scenario").set_value(SCENARIOS["spike"].name).run()
    assert at.session_state["result"].metrics["prunes"] == 0
    # Cambiar un valor después marca el escenario como modificado
    at.number_input(key="capacity").set_value(200.0).run()
    assert any("Has cambiado" in i.value for i in at.info)
