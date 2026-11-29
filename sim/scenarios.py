"""Escenarios predefinidos: configuraciones de partida que se cargan en la barra lateral.

Cada escenario usa solo lo que se puede configurar en el dashboard (perturbaciones periódicas
por tipo, estado inicial, fallos y administrador), así que al cargarlo se puede modificar
cualquier valor. Ver la sección *Escenarios* del README.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .models import AdminActionType, AdminPolicy, Component, Disturbance, DisturbanceProfile, Failure

NO_DISTURBANCES = DisturbanceProfile(deploy_gb=0.0, logs_gb_per_min=0.0)
ADMIN_FREE_20 = AdminPolicy(True, AdminActionType.FREE_NONREC, 20.0)  # el del dashboard por defecto


@dataclass(frozen=True)
class Scenario:
    key: str
    name: str
    description: str
    duration_h: int
    initial_pct: float
    initial_reclaimable_frac: float
    profile: DisturbanceProfile
    failures: tuple[Failure, ...] = ()
    admin_policy: AdminPolicy = field(default_factory=lambda: ADMIN_FREE_20)

    @property
    def duration_min(self) -> float:
        return self.duration_h * 60.0

    @property
    def disturbances(self) -> tuple[Disturbance, ...]:
        """Perturbaciones exactas (sin aleatoriedad)."""
        return self.profile.to_disturbances()


def _deploys(gb: float, every: float, logs: float = 0.005) -> DisturbanceProfile:
    return DisturbanceProfile(deploy_gb=gb, deploy_every_min=every, logs_gb_per_min=logs)


SCENARIOS: dict[str, Scenario] = {
    s.key: s
    for s in [
        Scenario(
            key="normal",
            name="1. Operación normal",
            description="Despliegues de 2 GB cada 30 min y logs lentos. Cada despliegue deja la imagen "
            "anterior como recuperable, así que el prune siempre tiene algo que borrar: diente de "
            "sierra acotado con un pico ≈ 83 % (sobreimpulso ≈ 3 puntos durante el tiempo muerto).",
            duration_h=24,
            initial_pct=60.0,
            initial_reclaimable_frac=0.25,
            profile=_deploys(2.0, 30.0),
        ),
        Scenario(
            key="spike",
            name="2. Pico momentáneo < periodo pending",
            description="Empieza en el 78 %. Cada 100 min aparecen 3 GB de ficheros temporales que se "
            "borran solos a los 2 min: el uso supera el 80 % menos tiempo que el periodo pending "
            "(30 min), Grafana pasa a PENDIENTE y vuelve a NORMAL sin disparar. 0 prunes.",
            duration_h=6,
            initial_pct=78.0,
            initial_reclaimable_frac=0.25,
            profile=DisturbanceProfile(deploy_gb=0.0, logs_gb_per_min=0.0, temp_gb=3.0, temp_every_min=100.0,
                                       temp_life_min=2.0),
        ),
        Scenario(
            key="frequent",
            name="3. Despliegues frecuentes",
            description="3 GB cada 10 min (0.3 GB/min) desde el 72 %. 1.er ciclo: durante el tiempo muerto "
            "(≈ 31 min) el uso sigue creciendo hasta ≈ 92 % (pico ≈ 80 % + ritmo × tiempo muerto), por "
            "encima del crítico (85 %): aviso al admin, pero el prune llega antes y el admin, al revisar, "
            "no actúa. 2.º ciclo: el disco se vuelve a llenar en ≈ 80 min, menos que el tiempo que se "
            "ignora la alerta (240 min): el prune queda bloqueado y el disco llega al 100 % hasta que "
            "actúa el admin.",
            duration_h=6,
            initial_pct=72.0,
            initial_reclaimable_frac=0.25,
            profile=_deploys(3.0, 10.0),
        ),
        Scenario(
            key="saturation",
            name="4. Saturación de Ansible",
            description="Solo el 10 % es recuperable y una base de datos crece 0.03 GB/min (no "
            "recuperable). El prune apenas libera espacio, el error sigue positivo, el tiempo que se "
            "ignora la alerta evita el chattering y, tras 2 prunes fallidos, se escala al admin, que "
            "libera 20 GB: solo el lazo manual recupera el control.",
            duration_h=24,
            initial_pct=72.0,
            initial_reclaimable_frac=0.10,
            profile=DisturbanceProfile(deploy_gb=1.0, deploy_every_min=120.0, logs_gb_per_min=0.0,
                                       volume_gb_per_min=0.03),
        ),
        Scenario(
            key="fast",
            name="5. Crecimiento muy rápido",
            description="Builds de 6 GB cada minuto desde el 60 %: el margen hasta el 80 % se agota en "
            "pocos minutos y el tiempo muerto (≈ 31 min) es mucho mayor. Se llega al 100 % (disco lleno) "
            "antes de que actúe el prune, y el disco se vuelve a llenar después.",
            duration_h=2,
            initial_pct=60.0,
            initial_reclaimable_frac=0.25,
            profile=DisturbanceProfile(deploy_gb=0.0, logs_gb_per_min=0.0, build_gb=6.0, build_every_min=1.0),
        ),
        Scenario(
            key="meas_down",
            name="6. Elemento de medición caído",
            description="Prometheus cae entre los minutos 60 y 360: lazo abierto. El controlador no ve "
            "el crecimiento (SIN DATOS, u = 0), la alerta *No data* avisa al admin, que no actúa, y el "
            "disco se llena. Al volver Prometheus el controlador actúa.",
            duration_h=8,
            initial_pct=70.0,
            initial_reclaimable_frac=0.25,
            profile=_deploys(2.0, 20.0),
            failures=(Failure(Component.PROMETHEUS, 60, 360),),
            admin_policy=AdminPolicy(False, AdminActionType.FREE_NONREC, 20.0),
        ),
        Scenario(
            key="ansible_down",
            name="7. Ansible caído",
            description="Ansible no está disponible en toda la simulación: Grafana dispara, pero no se "
            "libera nada (0 prunes). El controlador escala y el admin libera 15 GB cada vez.",
            duration_h=8,
            initial_pct=70.0,
            initial_reclaimable_frac=0.25,
            profile=_deploys(2.0, 20.0),
            failures=(Failure(Component.ANSIBLE, 0, 8 * 60),),
            admin_policy=AdminPolicy(True, AdminActionType.FREE_NONREC, 15.0),
        ),
    ]
}
