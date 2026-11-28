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


C_PROM_DOWN = "rgba(82,81,78,0.18)"
C_ANSIBLE_DOWN = "rgba(208,59,59,0.14)"
C_CHANGE = "#6250d6"


def _change_lines(fig: go.Figure, changes: list[float] | None, end: float, div: float) -> None:
    """Línea vertical discontinua en cada cambio de configuración hecho en pausa (hasta `end`)."""
    for t in changes or ():
        if t <= end:
            fig.add_vline(x=t / div, line=dict(color=C_CHANGE, width=1.5, dash="dash"))


def intervals(ts: pd.DataFrame, mask: np.ndarray) -> list[tuple[float, float]]:
    """Intervalos [inicio, fin) (s) en los que `mask` es verdadero (serie completa)."""
    tr = np.asarray(mask).astype(np.int8)
    t = ts["t_s"].to_numpy(dtype=float)
    edges = np.diff(np.r_[0, tr, 0])
    starts, ends = np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)
    step = t[1] - t[0] if len(t) > 1 else 1.0
    return [(t[a], t[b - 1] + step) for a, b in zip(starts, ends)]


def regime_intervals(ts: pd.DataFrame) -> list[tuple[float, float]]:
    """Intervalos en régimen transitorio."""
    return intervals(ts, ts["regime"].to_numpy() == 1)


def failure_intervals(ts: pd.DataFrame) -> dict[str, list[tuple[float, float]]]:
    """Periodos con Prometheus o Ansible caídos."""
    return {"Prometheus caído": intervals(ts, ts["prom_up"].to_numpy() == 0),
            "Ansible caído": intervals(ts, ts["ansible_up"].to_numpy() == 0)}


def _band_trace(spans: list[tuple[float, float]], end: float, div: float, y0: float, y1: float,
                color: str, name: str) -> go.Scatter | None:
    """Rectángulos verticales (hasta `end`) en un único trazo, separados por None."""
    bx: list = []
    by: list = []
    for a, b in spans:
        if a > end:
            break
        b = min(b, end)
        bx += [a / div, a / div, b / div, b / div, None]
        by += [y0, y1, y1, y0, None]
    if not bx:
        return None
    return go.Scatter(x=bx, y=by, fill="toself", fillcolor=color, line=dict(width=0), mode="lines",
                      name=name, hoverinfo="skip")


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
                 transient: list[tuple[float, float]] | None = None,
                 failures: dict[str, list[tuple[float, float]]] | None = None,
                 changes: list[float] | None = None) -> go.Figure:
    """Gráfica de uso. `ts` son las series (ya reducidas con `decimate`).

    `markers` (de `alerts.markers`) añade un símbolo por evento hasta el cursor.
    `transient` (de `regime_intervals`) sombrea los periodos en régimen transitorio; además se
    dibuja siempre la zona estacionaria θi ± STEADY_BAND_PCT. `failures` (de `failure_intervals`)
    sombrea en la parte alta de la gráfica los periodos con Prometheus o Ansible caídos.
    `changes` (instantes en s) marca con una línea discontinua cada cambio de configuración.

    Con `cursor_s` la línea se dibuja solo hasta ese instante (reproducción animada) y se marca
    con un cursor vertical; el eje X siempre abarca toda la simulación.
    """
    div, unit = time_axis(p.duration_s)
    if cursor_s is not None:
        ts = ts[ts["t_s"] <= cursor_s]
    x = ts["t_s"] / div

    fig = go.Figure()

    end = cursor_s if cursor_s is not None else p.duration_s
    # Periodos transitorios
    if transient:
        tr = _band_trace(transient, end, div, 0, 105, C_TRANSIENT, "Régimen transitorio")
        if tr is not None:
            fig.add_trace(tr)
    # Perturbaciones internas: franjas en la parte alta (101-105 %) para no tapar la línea de uso
    for (name, spans), (y0, y1), color in zip((failures or {}).items(), ((102, 105), (99, 102)),
                                               (C_PROM_DOWN, C_ANSIBLE_DOWN)):
        tr = _band_trace(spans, end, div, y0, y1, color, name)
        if tr is not None:
            fig.add_trace(tr)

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

    _change_lines(fig, changes, end, div)
    if cursor_s is not None:
        fig.add_vline(x=cursor_s / div, line=dict(color=C_FULL, width=1))

    fig.update_yaxes(title_text="Uso del disco (%)", range=[0, 105], gridcolor=C_GRID)
    fig.update_xaxes(title_text=f"Tiempo ({unit})", gridcolor=C_GRID, range=[0, p.duration_s / div])
    fig.update_layout(
        height=520, uirevision="usage", hovermode="x unified", margin=dict(l=60, r=20, t=40, b=50),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
    )
    return fig


def signal_bins(ts: pd.DataFrame, max_points: int = 1000) -> pd.DataFrame:
    """Series en intervalos regulares para las señales impulsivas (perturbación y u).

    `decimate` conserva los extremos del uso, pero perdería los escalones de las perturbaciones
    y los pulsos cortos de u. Aquí cada intervalo da el ritmo medio de entrada (GB/min) y el
    máximo de u, así ningún escalón ni orden se pierde al dibujar.
    """
    n = len(ts)
    w = max(1, -(-n // max_points))  # pasos por intervalo (redondeo hacia arriba)
    t = ts["t_s"].to_numpy(dtype=float)
    dt = t[1] - t[0] if n > 1 else 1.0
    starts = np.arange(0, n, w)
    lens = np.diff(np.r_[starts, n])
    gb = np.add.reduceat(ts["disturbance_gb"].to_numpy(dtype=float), starts)
    u = np.maximum.reduceat(ts["u"].to_numpy(), starts)
    return pd.DataFrame({"t_s": t[starts], "dist_gb_min": gb / (lens * dt) * 60.0, "u": u})


C_DIST = "#8a5cc2"
C_MEASURED = "#1baf7a"
C_ERROR = "#d03b3b"
C_U = "#52514e"

# (columna, origen, título, unidad del eje Y, color, forma de la línea)
SIGNALS = (
    ("theta_pct", "ts", "Señal de entrada · set point θi", "%", C_THETA, "hv"),
    ("usage_pct", "ts", "Señal de salida · uso real del disco", "%", C_USAGE, "linear"),
    ("dist_gb_min", "bins", "Perturbaciones · GB que entran", "GB/min", C_DIST, "hv"),
    ("error_pct", "ts", "Señal de error · e = f − θi", "puntos", C_ERROR, "linear"),
    ("measured_pct", "ts", "Señal medida · f (Prometheus)", "%", C_MEASURED, "linear"),
    ("u", "bins", "Salida del controlador · u", "u", C_U, "hv"),
)


def signal_figures(ts: pd.DataFrame, bins: pd.DataFrame, p: Params,
                   cursor_s: float | None = None, changes: list[float] | None = None) -> list[go.Figure]:
    """Las 6 gráficas de señales del lazo, una figura cada una, en el orden de `SIGNALS`.

    `ts` son las series reducidas (`decimate`) y `bins` las de `signal_bins`. Se dibujan hasta
    `cursor_s` con el eje X fijo a toda la simulación, como `usage_figure`. Las señales medida y
    de error quedan con huecos mientras Prometheus está caído (sin datos).
    """
    div, unit = time_axis(p.duration_s)
    if cursor_s is not None:
        ts = ts[ts["t_s"] <= cursor_s]
        bins = bins[bins["t_s"] <= cursor_s]
    figs = []
    for col, src, title, yunit, color, shape in SIGNALS:
        d = ts if src == "ts" else bins
        fmt = "%{y:.0f}" if col == "u" else "%{y:.3f}" if col == "dist_gb_min" else "%{y:.1f}"
        fig = go.Figure(go.Scatter(
            x=d["t_s"] / div, y=d[col], mode="lines", line=dict(color=color, width=2, shape=shape),
            connectgaps=False, hovertemplate=f"{fmt} {yunit}<extra></extra>",
        ))
        if col == "error_pct":
            fig.add_hline(y=0, line=dict(color=C_FULL, width=1, dash="dot"))
        if col == "u":
            fig.update_yaxes(range=[-0.1, 1.15], tickvals=[0, 1])
        elif col in ("theta_pct", "usage_pct", "measured_pct"):
            fig.update_yaxes(range=[0, 105])
        else:
            fig.update_yaxes(rangemode="tozero" if col == "dist_gb_min" else "normal")
        _change_lines(fig, changes, cursor_s if cursor_s is not None else p.duration_s, div)
        if cursor_s is not None:
            fig.add_vline(x=cursor_s / div, line=dict(color=C_FULL, width=1))
        fig.update_yaxes(title_text=yunit, gridcolor=C_GRID)
        fig.update_xaxes(title_text=f"Tiempo ({unit})", gridcolor=C_GRID, range=[0, p.duration_s / div])
        fig.update_layout(title=dict(text=title, font=dict(size=14)), height=260, showlegend=False,
                          uirevision=col, hovermode="x unified", margin=dict(l=60, r=20, t=40, b=45))
        figs.append(fig)
    return figs
