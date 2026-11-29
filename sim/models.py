"""Perturbaciones, fallos y acciones del administrador."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

import numpy as np


class DistKind(str, Enum):
    STEP = "escalón"
    RAMP = "rampa"
    DEPLOY = "despliegue"


class Component(str, Enum):
    PROMETHEUS = "medición (Prometheus)"
    ANSIBLE = "proceso (Ansible)"


class AdminActionType(str, Enum):
    NONE = "ninguna"
    PRUNE = "limpieza manual (prune)"
    FREE_NONREC = "liberar datos no recuperables (GB)"
    SET_THRESHOLD = "cambiar umbral (%)"
    RAISE_THRESHOLD = "subir el set point (puntos)"
    SILENCE = "silenciar alerta (min)"


RAMP_SEGMENT_MIN = 15.0  # con aleatoriedad, el ritmo de las rampas cambia cada 15 min


@dataclass(frozen=True)
class Disturbance:
    """Perturbación externa que entra en el punto suma.

    - STEP: suma `amount` GB en `start_min`. Si `every_min` > 0 se repite cada
      `every_min` minutos mientras t < `end_min`. `amount` puede ser negativo
      (p. ej. borrado de ficheros temporales). Si `lifetime_min` > 0, cada escalón se borra
      (se resta lo mismo) `lifetime_min` minutos después: ficheros temporales.
    - RAMP: suma `amount` GB/min de forma continua entre `start_min` y `end_min`.
    - DEPLOY: como STEP, pero cada escalón es una imagen nueva de `amount` GB que pasa a
      estar en uso (no recuperable) y la imagen anterior pasa a recuperable (la mueve el
      motor). `reclaimable` se ignora.

    `origin_min` desplaza todos los instantes (inicio y fin) sin aleatoriedad: se usa para las
    perturbaciones que empiezan con un cambio de configuración a mitad de la simulación.

    `variability` (0-1) añade aleatoriedad, uniforme en [x·(1 − v), x·(1 + v)]:
    - escalones: tamaño de cada escalón e intervalo hasta el siguiente (y el instante del primero);
    - rampas: el ritmo cambia cada `RAMP_SEGMENT_MIN` minutos.
    """

    kind: DistKind
    start_min: float
    amount: float
    reclaimable: bool
    end_min: float | None = None
    every_min: float = 0.0
    label: str = ""
    variability: float = 0.0
    origin_min: float = 0.0
    lifetime_min: float = 0.0

    def add_to(self, d_rec: np.ndarray, d_nonrec: np.ndarray, d_deploy: np.ndarray, dt_s: int,
               rng: np.random.Generator | None = None) -> None:
        n = len(d_rec)
        v = self.variability if rng is not None else 0.0

        def jitter(x: float) -> float:
            return x * rng.uniform(1.0 - v, 1.0 + v) if v > 0 else x

        if self.kind == DistKind.DEPLOY:
            target = d_deploy
        else:
            target = d_rec if self.reclaimable else d_nonrec
        origin_s = self.origin_min * 60
        end_s = origin_s + self.end_min * 60 if self.end_min is not None else n * dt_s
        if self.kind in (DistKind.STEP, DistKind.DEPLOY):
            t = origin_s + jitter(self.start_min * 60)
            while True:
                i = int(round(t / dt_s))
                if i >= n or (self.every_min > 0 and t >= end_s):
                    break
                if i >= 0:
                    amount = jitter(self.amount)
                    target[i] += amount
                    j = i + int(round(self.lifetime_min * 60 / dt_s))
                    if self.kind == DistKind.STEP and self.lifetime_min > 0 and j < n:
                        target[j] -= amount  # los temporales se borran al acabar su vida
                if self.every_min <= 0:
                    break
                t += max(float(dt_s), jitter(self.every_min * 60))
        else:
            i0 = max(0, int(round((origin_s + self.start_min * 60) / dt_s)))
            i1 = min(n, int(round(end_s / dt_s)))
            if i1 > i0:
                if v > 0:
                    seg = max(1, int(round(RAMP_SEGMENT_MIN * 60 / dt_s)))
                    for a in range(i0, i1, seg):
                        target[a:min(a + seg, i1)] += jitter(self.amount) / 60.0 * dt_s
                else:
                    target[i0:i1] += self.amount / 60.0 * dt_s


@dataclass(frozen=True)
class DisturbanceProfile:
    """Perturbaciones externas por tipo (AGENTS.md, sección Disturbances).

    Cada tipo tiene su clase fija:
    - Despliegues: escalones; la imagen nueva queda en uso y la anterior pasa a recuperable.
    - Logs sin rotación: rampa, no recuperable.
    - Builds de imágenes: escalones, recuperables.
    - Crecimiento de volúmenes/BD: rampa, no recuperable (satura Ansible).
    - Ficheros temporales en contenedores: escalones, no recuperables; si `temp_life_min` > 0
      cada escalón se borra solo ese tiempo después (0 = nunca).

    Los escalones se producen cada `*_every_min` minutos empezando en t = `*_every_min`.
    Un tipo queda desactivado si su cantidad o su periodo es 0.
    """

    deploy_gb: float = 2.0
    deploy_every_min: float = 30.0
    logs_gb_per_min: float = 0.005
    build_gb: float = 0.0
    build_every_min: float = 60.0
    volume_gb_per_min: float = 0.0
    temp_gb: float = 0.0
    temp_every_min: float = 60.0
    temp_life_min: float = 0.0

    def to_disturbances(self, variability: float = 0.0, origin_min: float = 0.0) -> tuple[Disturbance, ...]:
        """Perturbaciones activas; `variability` (0-1) las hace aleatorias (ver `Disturbance`).

        Con `origin_min` empiezan en ese instante: el primer escalón llega a origen + periodo.
        """
        out: list[Disturbance] = []
        v = variability

        def step(kind: DistKind, gb: float, every: float, rec: bool, label: str, life: float = 0.0) -> None:
            if gb > 0 and every > 0:
                out.append(Disturbance(kind, every, gb, rec, every_min=every, label=label, variability=v,
                                       origin_min=origin_min, lifetime_min=life))

        def ramp(rate: float, label: str) -> None:
            if rate > 0:
                out.append(Disturbance(DistKind.RAMP, 0.0, rate, False, label=label, variability=v,
                                       origin_min=origin_min))

        step(DistKind.DEPLOY, self.deploy_gb, self.deploy_every_min, False, "Despliegues")
        ramp(self.logs_gb_per_min, "Logs sin rotación")
        step(DistKind.STEP, self.build_gb, self.build_every_min, True, "Builds de imágenes")
        ramp(self.volume_gb_per_min, "Crecimiento de volúmenes/BD")
        step(DistKind.STEP, self.temp_gb, self.temp_every_min, False, "Ficheros temporales", self.temp_life_min)
        return tuple(out)


@dataclass(frozen=True)
class Failure:
    """Perturbación interna (fallo de un bloque del lazo) entre `start_min` y `end_min`."""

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
