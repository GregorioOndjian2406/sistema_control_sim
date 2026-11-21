"""Pruebas de las gráficas (régimen, marcadores)."""
import pandas as pd

from charts import decimate, regime_intervals, usage_figure
from sim import AdminPolicy, DisturbanceProfile, Params, SimConfig, simulate


def test_regime_intervals():
    ts = pd.DataFrame({"t_s": range(10), "regime": [1, 1, 0, 0, 1, 0, 0, 0, 1, 1]})
    assert regime_intervals(ts) == [(0, 2), (4, 5), (8, 10)]


def test_figure_has_regime_layers_up_to_cursor():
    p = Params()
    r = simulate(SimConfig(p, DisturbanceProfile().to_disturbances(), admin_policy=AdminPolicy(enabled=False)))
    tr = regime_intervals(r.timeseries)
    assert len(tr) >= 2
    fig = usage_figure(decimate(r.timeseries), p, cursor_s=tr[1][0] + 60, transient=tr)
    names = [t.name for t in fig.data]
    assert "Régimen transitorio" in names and any(n and n.startswith("Zona estacionaria") for n in names)
    band = next(t for t in fig.data if t.name == "Régimen transitorio")
    xs = [x for x in band.x if x is not None]
    assert max(xs) <= (tr[1][0] + 60) / 3600 + 1e-9  # no se dibuja más allá del cursor
