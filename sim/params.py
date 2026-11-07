"""Parámetros del sistema de control (sección 7 de AGENTS.md)."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Params:
    capacity_gb: float = 100.0
    threshold_pct: float = 80.0          # theta-i
    observation_pct: float = 70.0
    critical_pct: float = 95.0
    sample_period_s: int = 15            # T (Prometheus scrape + evaluación Grafana)
    pending_s: int = 120                 # temporizador de confirmación
    request_delay_s: int = 30            # retardo Request Ansible
    exec_delay_min_s: int = 10           # retardo de ejecución de Ansible (mín)
    exec_delay_max_s: int = 120          # retardo de ejecución de Ansible (máx)
    repeat_interval_s: int = 4 * 3600    # intervalo mínimo entre prunes automáticos (anti-chattering)
    admin_delay_min_s: int = 15 * 60
    admin_delay_max_s: int = 60 * 60
    initial_pct: float = 60.0
    initial_reclaimable_frac: float = 0.25   # fracción del uso inicial que es recuperable
    prune_efficiency: float = 0.9            # fracción de V-rec que libera un prune
    failures_to_escalate: int = 2            # prunes fallidos consecutivos antes de escalar
    duration_s: int = 24 * 3600
    dt_s: int = 1

    def validate(self) -> None:
        if self.capacity_gb <= 0:
            raise ValueError("La capacidad debe ser > 0")
        if not 0 <= self.initial_pct <= 100:
            raise ValueError("El uso inicial debe estar entre 0 y 100 %")
        if not 0 <= self.initial_reclaimable_frac <= 1:
            raise ValueError("La fracción recuperable debe estar entre 0 y 1")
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
