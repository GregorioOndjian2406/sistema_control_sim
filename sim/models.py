"""Perturbaciones, fallos y acciones del administrador."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

import numpy as np


class DistKind(str, Enum):
    STEP = "escalón"
    RAMP = "rampa"


class Component(str, Enum):
    PROMETHEUS = "medición (Prometheus)"
    ANSIBLE = "proceso (Ansible)"


class AdminActionType(str, Enum):
    NONE = "ninguna"
    PRUNE = "limpieza manual (prune)"
    FREE_NONREC = "liberar datos no recuperables (GB)"
    SET_THRESHOLD = "cambiar umbral (%)"
    SILENCE = "silenciar alerta (min)"


@dataclass(frozen=True)
class Disturbance:
    """Perturbación externa que entra en el punto suma.

    - STEP: suma `amount` GB en `start_min`. Si `every_min` > 0 se repite cada
      `every_min` minutos mientras t < `end_min`. `amount` puede ser negativo
      (p. ej. borrado de ficheros temporales).
    - RAMP: suma `amount` GB/min de forma continua entre `start_min` y `end_min`.
    """

    kind: DistKind
    start_min: float
    amount: float
    reclaimable: bool
    end_min: float | None = None
    every_min: float = 0.0
    label: str = ""

    def add_to(self, d_rec: np.ndarray, d_nonrec: np.ndarray, dt_s: int) -> None:
        n = len(d_rec)
        target = d_rec if self.reclaimable else d_nonrec
        end_s = (self.end_min if self.end_min is not None else n * dt_s / 60) * 60
        if self.kind == DistKind.STEP:
            t = self.start_min * 60
            while True:
                i = int(round(t / dt_s))
                if i >= n or (self.every_min > 0 and t >= end_s):
                    break
                if i >= 0:
                    target[i] += self.amount
                if self.every_min <= 0:
                    break
                t += self.every_min * 60
        else:
            i0 = max(0, int(round(self.start_min * 60 / dt_s)))
            i1 = min(n, int(round(end_s / dt_s)))
            if i1 > i0:
                target[i0:i1] += self.amount / 60.0 * dt_s


@dataclass(frozen=True)
class Failure:
    """Fallo interno de un bloque del lazo entre `start_min` y `end_min`."""

    component: Component
    start_min: float
    end_min: float

    def mask(self, n: int, dt_s: int) -> tuple[int, int]:
        i0 = max(0, int(round(self.start_min * 60 / dt_s)))
        i1 = min(n, int(round(self.end_min * 60 / dt_s)))
        return i0, i1


@dataclass(frozen=True)
class AdminPolicy:
    """Administrador simulado: responde a cada notificación tras un retardo aleatorio."""

    enabled: bool = True
    action: AdminActionType = AdminActionType.PRUNE
    value: float = 0.0


@dataclass(frozen=True)
class AdminAction:
    """Acción del administrador programada manualmente por el usuario."""

    time_min: float
    action: AdminActionType
    value: float = 0.0
