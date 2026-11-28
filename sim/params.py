"""Parámetros del sistema de control (ver AGENTS.md y la sección de decisiones del README)."""
from __future__ import annotations

from dataclasses import dataclass

# Banda de régimen estacionario: |uso − θi| <= STEADY_BAND_PCT puntos porcentuales.
# Fija (no editable) por decisión de diseño.
STEADY_BAND_PCT = 5.0


@dataclass(frozen=True)
class Params:
    capacity_gb: float = 100.0
    threshold_pct: float = 80.0          # theta-i (set point)
    observation_pct: float = 70.0        # solo referencia visual
    critical_pct: float = 85.0
    sample_period_s: int = 15            # T (Prometheus scrape + evaluación Grafana)
    pending_s: int = 30 * 60             # periodo pending de Grafana (temporizador de confirmación)
    request_delay_s: int = 30            # retardo Request Ansible
    exec_delay_min_s: int = 10           # retardo de ejecución de Ansible (mín)
    exec_delay_max_s: int = 120          # retardo de ejecución de Ansible (máx)
    repeat_interval_s: int = 240 * 60    # tiempo que se ignora la alerta entre prunes automáticos
    admin_delay_min_s: int = 15 * 60
    admin_delay_max_s: int = 60 * 60
    initial_pct: float = 60.0
    initial_reclaimable_frac: float = 0.25   # fracción del uso inicial que es recuperable
    prune_efficiency: float = 0.9            # fracción de V-rec que libera un prune
    prune_variability: float = 0.0           # 0-1: eficiencia aleatoria en [x·(1−v), x·(1+v)], máx. 1
    failures_to_escalate: int = 2            # prunes fallidos consecutivos antes de escalar
    duration_s: int = 48 * 3600
    dt_s: int = 1

    def validate(self) -> None:
        if self.capacity_gb <= 0:
            raise ValueError("La capacidad debe ser > 0")
        if not 0 <= self.initial_pct <= 100:
            raise ValueError("El uso inicial debe estar entre 0 y 100 %")
        if not 0 <= self.initial_reclaimable_frac <= 1:
            raise ValueError("La fracción recuperable debe estar entre 0 y 1")
        if not 0 <= self.prune_variability <= 1:
            raise ValueError("La variabilidad del prune debe estar entre 0 y 1")
        if not 0 <= self.prune_efficiency <= 1:
            raise ValueError("La eficiencia del prune debe estar entre 0 y 1")
        if self.exec_delay_min_s > self.exec_delay_max_s:
            raise ValueError("Retardo de ejecución: mín > máx")
        if self.admin_delay_min_s > self.admin_delay_max_s:
            raise ValueError("Retardo del administrador: mín > máx")
        if self.dt_s <= 0 or self.sample_period_s <= 0:
            raise ValueError("dt y T deben ser > 0")
        if self.sample_period_s % self.dt_s != 0:
            raise ValueError("T debe ser múltiplo de dt")
        if self.failures_to_escalate < 1:
            raise ValueError("Prunes fallidos antes de escalar debe ser >= 1")
