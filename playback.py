"""Lógica de reproducción animada (independiente de Streamlit para poder probarla)."""
from __future__ import annotations

import bisect

import numpy as np
import pandas as pd

SLOW_SPEED = 60.0        # velocidad de cámara lenta: 1 min simulado por segundo real
SLOW_BEFORE_S = 60.0     # la cámara lenta empieza 1 min antes de que u suba
SLOW_AFTER_S = 120.0     # y termina 2 min después de que acabe el prune
SLOW_MAX_S = 10 * 60.0   # duración máxima de cada ventana (p. ej. u = 1 durante horas en saturación)


def slow_windows(ts: pd.DataFrame) -> list[tuple[float, float]]:
    """Ventanas [inicio, fin] (s simulados) en las que se reproduce a cámara lenta.

    Cada ventana cubre un episodio de actuación: desde que u pasa a 1 (o Ansible empieza)
    hasta que termina Ansible y u vuelve a 0, con márgenes y una duración máxima.
    """
    active = ((ts["u"].to_numpy() == 1) | (ts["ansible_running"].to_numpy() == 1)).astype(np.int8)
    t = ts["t_s"].to_numpy(dtype=float)
    edges = np.diff(np.r_[0, active, 0])
    starts, ends = np.flatnonzero(edges == 1), np.flatnonzero(edges == -1) - 1
    out: list[tuple[float, float]] = []
    for a, b in zip(starts, ends):
        t0 = max(0.0, t[a] - SLOW_BEFORE_S)
        t1 = min(t[b] + SLOW_AFTER_S, t[a] + SLOW_MAX_S)
        if out and t0 <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], t1))
        else:
            out.append((t0, t1))
    return out


def in_window(t: float, windows: list[tuple[float, float]]) -> bool:
    i = bisect.bisect_right([w[0] for w in windows], t) - 1
    return i >= 0 and windows[i][0] <= t < windows[i][1]


def advance(t: float, real_dt: float, speed: float, windows: list[tuple[float, float]],
            slow_enabled: bool) -> tuple[float, bool]:
    """Avanza el cursor `real_dt` segundos reales. Devuelve (nuevo t, cámara lenta activa).

    Con cámara lenta, dentro de una ventana se avanza a min(speed, SLOW_SPEED); si a velocidad
    normal el salto de un fotograma pasaría por encima del inicio de una ventana, el cursor se
    detiene en ese inicio para no saltarse el episodio.
    """
    if not slow_enabled or not windows:
        return t + speed * real_dt, False
    if in_window(t, windows):
        return t + min(speed, SLOW_SPEED) * real_dt, True
    t_new = t + speed * real_dt
    starts = [w[0] for w in windows]
    i = bisect.bisect_right(starts, t)
    if i < len(starts) and starts[i] <= t_new:
        return starts[i], True
    return t_new, False
