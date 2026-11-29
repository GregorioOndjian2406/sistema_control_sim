"""Contadores, notificaciones y marcadores de eventos del dashboard."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from sim import engine as E


@dataclass(frozen=True)
class EventStyle:
    icon: str
    label: str
    toast: bool        # se muestra como notificación emergente durante la reproducción
    marker: str | None  # símbolo Plotly en la gráfica (None = sin marcador)
    color: str = "#52514e"


# Eventos que se muestran (el resto, p. ej. "info", se ocultan)
EVENT_STYLES: dict[str, EventStyle] = {
    E.EV_PENDING: EventStyle("⏳", "Alerta pendiente", False, None),
    E.EV_FIRED: EventStyle("🚨", "Alerta disparada", True, "triangle-up", "#6250d6"),
    E.EV_REPEAT: EventStyle("🔁", "Alerta repetida", True, "triangle-up-open", "#6250d6"),
    E.EV_SUPPRESSED: EventStyle("🔕", "Alerta ignorada", True, "triangle-down-open", "#52514e"),
    E.EV_EXEC: EventStyle("🧹", "Prune ejecutado", True, "circle", "#1baf7a"),
    E.EV_ANSIBLE_FAIL: EventStyle("⚠️", "Ansible sin efecto", True, "x", "#52514e"),
    E.EV_ESCALATION: EventStyle("📨", "Notificación al admin", True, "diamond", "#e87ba4"),
    E.EV_RESOLVED: EventStyle("✅", "Alerta resuelta", False, None),
    E.EV_NODATA: EventStyle("📵", "Sin datos (Prometheus caído)", True, "square-x-open", "#52514e"),
    E.EV_DATA_BACK: EventStyle("📶", "Prometheus recuperado", True, None),
    E.EV_ADMIN: EventStyle("🛠️", "Acción del admin", True, "square", "#008300"),
    E.EV_ADMIN_SKIP: EventStyle("🆗", "Admin: no hace falta actuar", True, "square-open", "#008300"),
    E.EV_CRITICAL: EventStyle("🔥", "Uso crítico", True, None),
    E.EV_OUTAGE: EventStyle("💥", "Disco lleno: servicio caído", True, "star", "#d03b3b"),
    E.EV_RECOVERED: EventStyle("🩹", "Servicio recuperado", False, None),
    E.EV_CHANGE: EventStyle("🔧", "Cambio de configuración", True, None),
}

# Contadores: etiqueta -> tipos de evento que suman
COUNTERS: dict[str, tuple[str, ...]] = {
    "Alertas disparadas": (E.EV_FIRED, E.EV_REPEAT),
    "Prunes ejecutados": (E.EV_EXEC,),
    "Notificaciones al admin": (E.EV_ESCALATION,),
    "Alertas ignoradas": (E.EV_SUPPRESSED,),
}
COUNTER_HELP = {
    "Alertas disparadas": "Grafana dispara (e > 0 durante el periodo pending) o repite la orden al acabar "
                          "el tiempo que se ignora la alerta.",
    "Prunes ejecutados": "docker system prune -f ejecutado por Ansible.",
    "Notificaciones al admin": "Tras 2 prunes fallidos seguidos o con uso ≥ 85 % (crítico).",
    "Alertas ignoradas": "La alerta se disparó dentro del tiempo que se ignora la alerta: no se lanza prune.",
}


def visible_events(events: pd.DataFrame) -> pd.DataFrame:
    return events[events["tipo"].isin(list(EVENT_STYLES))]


def counts(events: pd.DataFrame, cursor_s: float) -> dict[str, tuple[int, int]]:
    """Por contador: (eventos hasta el cursor, total de la simulación)."""
    out = {}
    for label, kinds in COUNTERS.items():
        t = events.loc[events["tipo"].isin(kinds), "t_s"]
        out[label] = (int((t <= cursor_s).sum()), len(t))
    return out


def recent(events: pd.DataFrame, cursor_s: float, n: int = 8) -> pd.DataFrame:
    """Últimos `n` eventos visibles hasta el cursor, del más reciente al más antiguo."""
    ev = visible_events(events)
    return ev[ev["t_s"] <= cursor_s].tail(n).iloc[::-1]


def toasts_between(events: pd.DataFrame, t0: float, t1: float) -> pd.DataFrame:
    """Eventos con notificación emergente en el intervalo (t0, t1]."""
    kinds = [k for k, s in EVENT_STYLES.items() if s.toast]
    ev = events[events["tipo"].isin(kinds)]
    return ev[(ev["t_s"] > t0) & (ev["t_s"] <= t1)]


def markers(events: pd.DataFrame, ts: pd.DataFrame, dt_s: int) -> pd.DataFrame:
    """Eventos con marcador en la gráfica y el uso del disco en ese instante (columna `y`)."""
    kinds = [k for k, s in EVENT_STYLES.items() if s.marker]
    ev = events[events["tipo"].isin(kinds)].copy()
    idx = np.clip((ev["t_s"] / dt_s).round().astype(int), 0, len(ts) - 1)
    ev["y"] = ts["usage_pct"].to_numpy()[idx]
    return ev
