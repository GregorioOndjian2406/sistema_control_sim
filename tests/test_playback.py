"""Pruebas de la lógica de reproducción (cámara lenta)."""
import pandas as pd
import pytest

from playback import SLOW_SPEED, advance, in_window, slow_windows
from sim import AdminPolicy, DisturbanceProfile, Params, SimConfig, simulate


def _ts(u, running=None):
    return pd.DataFrame({"t_s": range(len(u)), "u": u, "ansible_running": running or [0] * len(u)})


def test_windows_cover_actuation_with_margins():
    u = [0] * 1000 + [1] * 100 + [0] * 2000
    run = [0] * 1030 + [1] * 90 + [0] * 1980
    (w,) = slow_windows(_ts(u, run))
    assert w == (1000 - 60, 1119 + 120)


def test_window_capped_when_u_stays_high():
    u = [0] * 100 + [1] * 5000
    (w,) = slow_windows(_ts(u))
    assert w == (40, 100 + 600)


def test_advance_slows_inside_window_and_stops_at_start():
    w = [(1000.0, 1300.0)]
    assert advance(1100, 0.2, 3600, w, True) == (1100 + SLOW_SPEED * 0.2, True)
    # Un fotograma a 1 día/s saltaría la ventana: se detiene en su inicio
    assert advance(0, 0.2, 86400, w, True) == (1000.0, True)
    # Sin cámara lenta no se frena
    assert advance(0, 0.2, 86400, w, False) == (pytest.approx(17280), False)
    assert advance(2000, 0.2, 3600, w, True) == (2720, False)
    assert in_window(1000, w) and not in_window(1300, w)


def test_every_prune_falls_in_a_window():
    cfg = SimConfig(Params(), DisturbanceProfile().to_disturbances(), admin_policy=AdminPolicy(enabled=False))
    res = simulate(cfg)
    windows = slow_windows(res.timeseries)
    execs = res.events[res.events["tipo"] == "Ansible ejecutado"]["t_s"]
    assert len(execs) >= 2 and len(windows) == len(execs)
    assert all(in_window(t, windows) for t in execs)
