"""Escenarios predefinidos (sección 10 de AGENTS.md)."""
from __future__ import annotations

from dataclasses import dataclass, field

from .models import (
    AdminActionType,
    AdminPolicy,
    Component,
    Disturbance,
    DistKind,
    Failure,
)

S, R, D = DistKind.STEP, DistKind.RAMP, DistKind.DEPLOY


@dataclass(frozen=True)
class Scenario:
    key: str
    name: str
    description: str
    duration_min: float
    initial_pct: float
    initial_reclaimable_frac: float
    disturbances: tuple[Disturbance, ...]
    failures: tuple[Failure, ...] = ()
    admin_policy: AdminPolicy = field(default_factory=AdminPolicy)


def _deployments(start: float, every: float, end: float, gb: float = 2.0) -> Disturbance:
    return Disturbance(D, start, gb, False, end_min=end, every_min=every, label="Despliegues (imagen anterior recuperable)")


def _logs(rate: float, start: float = 0.0, end: float | None = None) -> Disturbance:
    return Disturbance(R, start, rate, False, end_min=end, label="Logs sin rotación")


SCENARIOS: dict[str, Scenario] = {
    s.key: s
    for s in [
        Scenario(
            key="normal",
            name="1. Operación normal",
            description="Despliegues periódicos (2 GB cada 30 min) y logs moderados. "
            "Se espera un diente de sierra acotado entre el nivel post-prune y el 80 %.",
            duration_min=24 * 60,
            initial_pct=60.0,
            initial_reclaimable_frac=0.25,
            disturbances=(_deployments(10, 30, 24 * 60), _logs(0.005)),
        ),
        Scenario(
            key="spike",
            name="2. Pico momentáneo < periodo pending",
            description="Ficheros temporales (+3 GB no recuperables) que se borran a los 90 s. "
            "El uso supera el 80 % menos que el periodo pending: el temporizador evita la actuación.",
            duration_min=90,
            initial_pct=78.0,
            initial_reclaimable_frac=0.25,
            disturbances=(
                Disturbance(S, 30, 3.0, False, label="Ficheros temporales"),
                Disturbance(S, 31.5, -3.0, False, label="Borrado de temporales"),
            ),
        ),
        Scenario(
            key="burst",
            name="3. Ráfaga de despliegues",
            description="10 despliegues de 2 GB, uno por minuto. Permite medir el uso máximo "
            "alcanzado durante el tiempo muerto del lazo.",
            duration_min=180,
            initial_pct=72.0,
            initial_reclaimable_frac=0.25,
            disturbances=(_deployments(20, 1, 30), _logs(0.005)),
        ),
        Scenario(
            key="saturation",
            name="4. Saturación de Ansible",
            description="Base de datos creciendo (no recuperable). El prune apenas libera espacio, "
            "el controlador escala al admin y el intervalo de repetición evita el chattering. "
            "Solo el lazo manual (liberar datos no recuperables) estabiliza el sistema.",
            duration_min=24 * 60,
            initial_pct=72.0,
            initial_reclaimable_frac=0.10,
            disturbances=(
                Disturbance(R, 0, 0.03, False, label="Crecimiento de volumen/BD"),
                _deployments(60, 120, 24 * 60, gb=1.0),
            ),
            admin_policy=AdminPolicy(True, AdminActionType.FREE_NONREC, 20.0),
        ),
        Scenario(
            key="fast",
            name="5. Crecimiento muy rápido (> 5 GB/min)",
            description="Bucle de builds escribiendo 6 GB/min durante 8 min. El tiempo muerto "
            "(~31 min) es mayor que el margen: se alcanza el 95 % y el 100 %.",
            duration_min=60,
            initial_pct=60.0,
            initial_reclaimable_frac=0.25,
            disturbances=(Disturbance(R, 10, 6.0, True, end_min=18, label="Builds de imágenes"),),
        ),
        Scenario(
            key="meas_down",
            name="6. Elemento de medición caído",
            description="Prometheus cae entre los minutos 60 y 360. El controlador no ve el "
            "crecimiento (lazo abierto); la alerta 'No data' avisa al admin.",
            duration_min=8 * 60,
            initial_pct=70.0,
            initial_reclaimable_frac=0.25,
            disturbances=(_deployments(10, 20, 8 * 60), _logs(0.005)),
            failures=(Failure(Component.PROMETHEUS, 60, 360),),
            admin_policy=AdminPolicy(True, AdminActionType.NONE, 0.0),
        ),
        Scenario(
            key="ansible_down",
            name="7. Ansible caído",
            description="Ansible no está disponible durante toda la simulación: el controlador "
            "dispara pero no se libera espacio y escala al admin.",
            duration_min=8 * 60,
            initial_pct=70.0,
            initial_reclaimable_frac=0.25,
            disturbances=(_deployments(10, 20, 8 * 60), _logs(0.005)),
            failures=(Failure(Component.ANSIBLE, 0, 8 * 60),),
            admin_policy=AdminPolicy(True, AdminActionType.FREE_NONREC, 15.0),
        ),
    ]
}
