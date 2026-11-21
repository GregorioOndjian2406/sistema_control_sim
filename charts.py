"""Gráficas Plotly del dashboard."""
from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from alerts import EVENT_STYLES
from sim.params import STEADY_BAND_PCT, Params

C_USAGE = "#2a78d6"
C_NONREC = "rgba(120,120,115,0.35)"
C_REC = "rgba(42,120,214,0.15)"
C_THETA = "#ec835a"
C_CRIT = "#d03b3b"
C_FULL = "#52514e"
C_GRID = "rgba(128,128,128,0.18)"
C_STEADY = "rgba(27,175,122,0.12)"      # zona estacionaria θi ± 5
C_TRANSIENT = "rgba(250,178,25,0.13)"   # periodos en régimen transitorio


def regime_intervals(ts: pd.DataFrame) -> list[tuple[float, float]]:
    """Intervalos [inicio, fin) (s) en régimen transitorio, a partir de la serie completa."""
    tr = (ts["regime"].to_numpy() == 1).astype(np.int8)
    t = ts["t_s"].to_numpy(dtype=float)
    edges = np.diff(np.r_[0, tr, 0])
    starts, ends = np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)
    step = t[1] - t[0] if len(t) > 1 else 1.0
    return [(t[a], t[b - 1] + step) for a, b in zip(starts, ends)]


def time_axis(duration_s: float) -> tuple[float, str]:
    """Divisor y unidad del eje de tiempo: horas hasta 3 días, días a partir de ahí."""
    return (86400.0, "días") if duration_s > 72 * 3600 else (3600.0, "h")


def decimate(ts: pd.DataFrame, max_points: int = 2000) -> pd.DataFrame:
    """Reduce puntos para dibujar, conservando los extremos locales (picos y bajadas del prune)."""
    n = len(ts)
    stride = max(1, n // max_points)
    if stride == 1:
        return ts
    u = ts["usage_pct"].to_numpy()
    idx = []
    for a in range(0, n, stride):
        b = min(n, a + stride)
        seg = u[a:b]
        idx += [a, a + int(np.argmax(seg)), a + int(np.argmin(seg))]
    idx.append(n - 1)
    return ts.iloc[sorted(set(idx))]


def usage_figure(ts: pd.DataFrame, p: Params, cursor_s: float | None = None,
                 markers: pd.DataFrame | None = None,
                 transient: list[tuple[float, float]] | None = None) -> go.Figure:
    """Gráfica de uso. `ts` son las series (ya reducidas con `decimate`).

    `markers` (de `alerts.markers`) añade un símbolo por evento hasta el cursor.
    `transient` (de `regime_intervals`) sombrea los periodos en régimen transitorio; además se
    dibuja siempre la zona estacionaria θi ± STEADY_BAND_PCT.

    Con `cursor_s` la línea se dibuja solo hasta ese instante (reproducción animada) y se marca
    con un cursor vertical; el eje X siempre abarca toda la simulación.
    """
    div, unit = time_axis(p.duration_s)
    if cursor_s is not None:
        ts = ts[ts["t_s"] <= cursor_s]
    x = ts["t_s"] / div

    fig = go.Figure()

    # Periodos transitorios (un único trazo con rectángulos separados por None)
    if transient:
        end = cursor_s if cursor_s is not None else p.duration_s
        bx: list = []
        by: list = []
        for a, b in transient:
            if a > end:
                break
            b = min(b, end)
            bx += [a / div, a / div, b / div, b / div, None]
            by += [0, 105, 105, 0, None]
        if bx:
            fig.add_trace(go.Scatter(x=bx, y=by, fill="toself", fillcolor=C_TRANSIENT, line=dict(width=0),
                                     mode="lines", name="Régimen transitorio", hoverinfo="skip"))

    # Zona estacionaria θi ± banda, hasta el final del eje (con el θi del último punto dibujado)
    theta = ts["theta_pct"].to_numpy()
    if len(theta):
        zx = np.r_[x.to_numpy(), p.duration_s / div]
        zt = np.r_[theta, theta[-1]]
        fig.add_trace(go.Scatter(x=zx, y=zt - STEADY_BAND_PCT, line=dict(width=0, shape="hv"),
                                 hoverinfo="skip", showlegend=False))
        fig.add_trace(go.Scatter(x=zx, y=zt + STEADY_BAND_PCT, fill="tonexty", fillcolor=C_STEADY,
                                 line=dict(width=0, shape="hv"), hoverinfo="skip",
                                 name=f"Zona estacionaria (θi ± {STEADY_BAND_PCT:.0f})"))

    fig.add_trace(go.Scatter(
        x=x, y=ts["nonrec_pct"], name="No recuperable", fill="tozeroy", line=dict(width=0),
        fillcolor=C_NONREC, hovertemplate="%{y:.1f} %<extra>No recuperable</extra>",
    ))
    fig.add_trace(go.Scatter(
        x=x, y=ts["usage_pct"], name="Uso del disco", fill="tonexty", fillcolor=C_REC,
        line=dict(color=C_USAGE, width=2), hovertemplate="%{y:.1f} %<extra>Uso del disco</extra>",
    ))
    fig.add_trace(go.Scatter(
        x=x, y=ts["theta_pct"], name="Set point θi", line=dict(color=C_THETA, width=1.5, dash="dash", shape="hv"),
        hovertemplate="%{y:.1f} %<extra>θi</extra>",
    ))
    for y, color, label in ((p.critical_pct, C_CRIT, f"Crítico {p.critical_pct:.0f} %"),
                            (100.0, C_FULL, "Disco lleno 100 %")):
        fig.add_hline(y=y, line=dict(color=color, width=1, dash="dot"), annotation_text=label,
                      annotation_position="top left", annotation_font=dict(size=10, color=color))

    if markers is not None and not markers.empty:
        if cursor_s is not None:
            markers = markers[markers["t_s"] <= cursor_s]
        for kind, sub in markers.groupby("tipo", sort=False):
            st_ = EVENT_STYLES[kind]
            fig.add_trace(go.Scatter(
                x=sub["t_s"] / div, y=sub["y"], mode="markers", name=st_.label,
                marker=dict(symbol=st_.marker, color=st_.color, size=11, line=dict(width=1.5, color=st_.color)),
                text=sub["mensaje"], hovertemplate="%{text}<extra>" + st_.label + "</extra>",
            ))

    if cursor_s is not None:
        fig.add_vline(x=cursor_s / div, line=dict(color=C_FULL, width=1))

    fig.update_yaxes(title_text="Uso del disco (%)", range=[0, 105], gridcolor=C_GRID)
    fig.update_xaxes(title_text=f"Tiempo ({unit})", gridcolor=C_GRID, range=[0, p.duration_s / div])
    fig.update_layout(
        height=520, uirevision="usage", hovermode="x unified", margin=dict(l=60, r=20, t=40, b=50),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
    )
    return fig
