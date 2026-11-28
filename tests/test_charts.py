"""Pruebas de las gráficas (régimen, marcadores)."""
import pandas as pd

import numpy as np
import pytest

from charts import SIGNALS, decimate, regime_intervals, signal_bins, signal_figures, usage_figure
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


def test_signal_columns_and_bins_keep_all_disturbance():
    p = Params()
    r = simulate(SimConfig(p, DisturbanceProfile().to_disturbances(), admin_policy=AdminPolicy(enabled=False)))
    ts = r.timeseries
    err = ts["error_pct"].dropna()
    assert (err == (ts["measured_pct"] - ts["theta_pct"]).dropna()).all()
    bins = signal_bins(ts, 500)
    assert len(bins) <= 500
    step = bins["t_s"].diff().dropna().iloc[0]
    # El total de GB que entran se conserva al agrupar (ritmo · duración del intervalo)
    lens = np.diff(np.r_[bins["t_s"].to_numpy(), ts["t_s"].iloc[-1] + p.dt_s])
    assert (bins["dist_gb_min"] * lens / 60).sum() == pytest.approx(ts["disturbance_gb"].sum())
    assert step > 0
    # Ningún pulso de u se pierde
    assert bins["u"].max() == ts["u"].max() == 1


def test_signal_figures_cut_at_cursor():
    p = Params()
    r = simulate(SimConfig(p, DisturbanceProfile().to_disturbances(), admin_policy=AdminPolicy(enabled=False)))
    cursor = 10 * 3600
    figs = signal_figures(decimate(r.timeseries), signal_bins(r.timeseries), p, cursor)
    assert [f.layout.title.text for f in figs] == [s[2] for s in SIGNALS]
    for f in figs:
        assert max(f.data[0].x) <= cursor / 3600 + 1e-9
        assert tuple(f.layout.xaxis.range) == (0, p.duration_s / 3600)
