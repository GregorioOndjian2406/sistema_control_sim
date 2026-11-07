"""Gráficas Plotly de los resultados de la simulación."""
from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from sim import engine as E
from sim.engine import SimResult, State
from sim.params import Params

# Paleta (categórica en orden fijo + colores de estado reservados para los umbrales)
C_REAL = "#2a78d6"
C_MEAS = "#eb6834"
C_NONREC = "rgba(120,120,115,0.16)"
C_U = "#2a78d6"
C_RUN = "#1baf7a"
C_OBS = "#fab219"     # warning
C_THETA = "#ec835a"   # serious
C_CRIT = "#d03b3b"    # critical
C_FULL = "#52514e"
C_GRID = "rgba(128,128,128,0.18)"

MARKERS = {
    E.EV_FIRED: dict(symbol="triangle-up", color="#6250d6", name="Alerta disparada"),
    E.EV_REPEAT: dict(symbol="triangle-up-open", color="#6250d6", name="Orden repetida"),
    E.EV_SUPPRESSED: dict(symbol="triangle-down-open", color="#52514e", name="Prune bloqueado (anti-chattering)"),
    E.EV_EXEC: dict(symbol="circle", color="#1baf7a", name="Ansible ejecutado"),
    E.EV_ANSIBLE_FAIL: dict(symbol="x", color="#52514e", name="Ansible sin efecto"),
    E.EV_ESCALATION: dict(symbol="diamond", color="#e87ba4", name="Notificación al admin"),
    E.EV_ADMIN: dict(symbol="square", color="#008300", name="Acción del admin"),
    E.EV_OUTAGE: dict(symbol="star", color=C_CRIT, name="Caída del servicio"),
}

STATE_LABELS = {
    State.NO_DATA: "SIN DATOS",
    State.NORMAL: "NORMAL",
    State.PENDING: "PENDIENTE",
    State.FIRING: "DISPARADA",
}


def time_unit(duration_s: float) -> tuple[float, str]:
    return (3600.0, "h") if duration_s > 6 * 3600 else (60.0, "min")


def _decimate(ts: pd.DataFrame, max_points: int = 12000) -> pd.DataFrame:
    stride = max(1, len(ts) // max_points)
    if stride == 1:
        return ts
    keep = np.zeros(len(ts), dtype=bool)
    keep[::stride] = True
    # Conservar los puntos donde cambian u/estado para no perder flancos
    for col in ("u", "state", "ansible_running"):
        ch = np.flatnonzero(np.diff(ts[col].to_numpy()) != 0)
        keep[ch] = True
        keep[np.minimum(ch + 1, len(ts) - 1)] = True
    keep[-1] = True
    return ts[keep]


def build_figure(res: SimResult, p: Params) -> go.Figure:
    div, unit = time_unit(p.duration_s)
    ts = _decimate(res.timeseries)
    x = ts["t_s"] / div
    fig = make_subplots(
        rows=3,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.06,
        row_heights=[0.62, 0.19, 0.19],
        subplot_titles=(
            "Uso del disco: real vs. medido",
            "Señal de control u(t) y ejecución de Ansible",
            "Estado del controlador (Grafana)",
        ),
    )

    # --- Fila 1: uso
    fig.add_trace(
        go.Scatter(x=x, y=ts["nonrec_pct"], name="Datos no recuperables", fill="tozeroy",
                   line=dict(width=0), fillcolor=C_NONREC,
                   hovertemplate="%{y:.1f} %<extra>No recuperable</extra>"),
        row=1, col=1,
    )
    fig.add_trace(
        go.Scatter(x=x, y=ts["usage_pct"], name="Uso real", line=dict(color=C_REAL, width=2),
                   hovertemplate="%{y:.2f} %<extra>Uso real</extra>"),
        row=1, col=1,
    )
    fig.add_trace(
        go.Scatter(x=x, y=ts["measured_pct"], name="Uso medido (Prometheus)",
                   line=dict(color=C_MEAS, width=2, dash="dot", shape="hv"), connectgaps=False,
                   hovertemplate="%{y:.2f} %<extra>Medido</extra>"),
        row=1, col=1,
    )
    fig.add_trace(
        go.Scatter(x=x, y=ts["theta_pct"], name="θi (umbral)",
                   line=dict(color=C_THETA, width=1.5, dash="dash", shape="hv"),
                   hovertemplate="%{y:.1f} %<extra>θi</extra>"),
        row=1, col=1,
    )
    for y, color, label in (
        (p.observation_pct, C_OBS, f"Observación {p.observation_pct:.0f} %"),
        (p.critical_pct, C_CRIT, f"Crítico {p.critical_pct:.0f} %"),
        (100.0, C_FULL, "Caída 100 %"),
    ):
        fig.add_hline(y=y, line=dict(color=color, width=1, dash="dot"), row=1, col=1,
                      annotation_text=label, annotation_position="top left",
                      annotation_font=dict(size=10, color=C_FULL))

    # Periodos de fallo de los bloques del lazo
    for col, label, color in (("prom_up", "Prometheus caído", "rgba(82,81,78,0.12)"),
                              ("ansible_up", "Ansible caído", "rgba(208,59,59,0.10)")):
        up = res.timeseries[col].to_numpy()
        down = np.flatnonzero(np.diff(np.r_[1, up, 1]) != 0)
        for a, b in zip(down[::2], down[1::2]):
            t0 = res.timeseries["t_s"].iloc[a] / div
            t1 = res.timeseries["t_s"].iloc[min(b, len(up) - 1)] / div
            for r in (1, 2, 3):
                fig.add_vrect(x0=t0, x1=t1, fillcolor=color, line_width=0, row=r, col=1,
                              annotation_text=label if r == 1 else None,
                              annotation_position="top right",
                              annotation_font=dict(size=10, color=C_FULL))

    # Marcadores de eventos
    full = res.timeseries
    ev = res.events
    for kind, style in MARKERS.items():
        sub = ev[ev["tipo"] == kind]
        if sub.empty:
            continue
        idx = np.clip((sub["t_s"] / p.dt_s).round().astype(int), 0, len(full) - 1)
        yv = full["usage_pct"].to_numpy()[idx]
        fig.add_trace(
            go.Scatter(
                x=sub["t_s"] / div, y=yv, mode="markers", name=style["name"],
                marker=dict(symbol=style["symbol"], color=style["color"], size=11,
                            line=dict(width=1.5, color=style["color"])),
                text=sub["mensaje"],
                hovertemplate="%{text}<extra>" + style["name"] + "</extra>",
            ),
            row=1, col=1,
        )

    # --- Fila 2: u(t)
    fig.add_trace(
        go.Scatter(x=x, y=ts["ansible_running"], name="Ansible ejecutándose", fill="tozeroy",
                   line=dict(width=0, shape="hv"), fillcolor="rgba(27,175,122,0.35)",
                   hovertemplate="%{y}<extra>Ansible ejecutándose</extra>"),
        row=2, col=1,
    )
    fig.add_trace(
        go.Scatter(x=x, y=ts["u"], name="u(t)", line=dict(color=C_U, width=2, shape="hv"),
                   hovertemplate="u = %{y}<extra></extra>"),
        row=2, col=1,
    )

    # --- Fila 3: estado
    fig.add_trace(
        go.Scatter(x=x, y=ts["state"], name="Estado", line=dict(color="#52514e", width=2, shape="hv"),
                   showlegend=False,
                   customdata=[STATE_LABELS[State(s)] for s in ts["state"]],
                   hovertemplate="%{customdata}<extra>Estado</extra>"),
        row=3, col=1,
    )

    fig.update_yaxes(title_text="% de uso", range=[0, 105], gridcolor=C_GRID, row=1, col=1)
    fig.update_yaxes(title_text="u", range=[-0.1, 1.2], tickvals=[0, 1], gridcolor=C_GRID, row=2, col=1)
    fig.update_yaxes(tickvals=[s.value for s in State], ticktext=[STATE_LABELS[s] for s in State],
                     range=[-1.4, 2.4], gridcolor=C_GRID, row=3, col=1)
    fig.update_xaxes(gridcolor=C_GRID, showspikes=True, spikemode="across", spikethickness=1,
                     spikedash="dot", spikecolor="#888")
    fig.update_xaxes(title_text=f"Tiempo ({unit})", row=3, col=1)
    fig.update_layout(
        height=820,
        hovermode="x unified",
        legend=dict(orientation="h", yanchor="bottom", y=1.04, xanchor="left", x=0),
        margin=dict(l=60, r=20, t=90, b=50),
    )
    return fig
