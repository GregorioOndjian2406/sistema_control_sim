"""Motor de simulación en tiempo discreto (paso dt) del lazo de control de disco."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum

import numpy as np
import pandas as pd

from .models import (
    AdminAction,
    AdminActionType,
    AdminPolicy,
    Component,
    Disturbance,
    Failure,
)
from .params import STEADY_BAND_PCT, Params


class Regime(IntEnum):
    """Régimen del sistema: estacionario si |uso − θi| <= STEADY_BAND_PCT, si no transitorio."""

    STEADY = 0
    TRANSIENT = 1


class State(IntEnum):
    NO_DATA = -1
    NORMAL = 0
    PENDING = 1
    FIRING = 2


# Tipos de evento (columna "tipo" del registro)
EV_PENDING = "pendiente"
EV_FIRED = "alerta disparada"
EV_REPEAT = "alerta repetida"
EV_SUPPRESSED = "prune bloqueado"
EV_RESOLVED = "resuelta"
EV_REQUEST = "petición a Ansible"
EV_EXEC = "Ansible ejecutado"
EV_ANSIBLE_FAIL = "Ansible sin efecto"
EV_ESCALATION = "notificación al admin"
EV_ADMIN = "acción del admin"
EV_ADMIN_SKIP = "admin sin acción"
EV_NODATA = "sin datos"
EV_DATA_BACK = "datos recuperados"
EV_CRITICAL = "crítico"
EV_OUTAGE = "caída del servicio"
EV_RECOVERED = "servicio recuperado"
EV_REGIME = "régimen"
EV_CHANGE = "cambio de configuración"
EV_INFO = "info"


@dataclass(frozen=True)
class SimConfig:
    params: Params = field(default_factory=Params)
    disturbances: tuple[Disturbance, ...] = ()
    failures: tuple[Failure, ...] = ()
    admin_policy: AdminPolicy = field(default_factory=AdminPolicy)
    admin_actions: tuple[AdminAction, ...] = ()
    seed: int = 0
    changes: tuple[ConfigChange, ...] = ()


@dataclass(frozen=True)
class ConfigChange:
    """Nueva configuración que rige desde `t_s` (cambio hecho con la simulación en pausa).

    Lo anterior a `t_s` no cambia: el estado de la planta y del controlador continúa. De `cfg` se
    usan los parámetros (salvo el estado inicial, `dt_s` y `sample_period_s`), las perturbaciones
    (que deben empezar en `t_s`, ver `DisturbanceProfile.to_disturbances(origin_min=...)`), los
    fallos y las acciones del admin dentro del tramo, y la política del admin. La duración total
    es la del último cambio. `cfg.changes` se ignora.
    """

    t_s: float
    cfg: SimConfig
    label: str = ""


@dataclass
class SimResult:
    timeseries: pd.DataFrame
    events: pd.DataFrame
    metrics: dict
    dead_times_s: list[float]


@dataclass
class _Job:
    """Ejecución de Ansible en curso."""

    t_request: float
    t_start: float
    t_finish: float
    manual: bool


class _Simulator:
    def __init__(self, cfg: SimConfig):
        p = cfg.params
        p.validate()
        self.cfg = cfg
        self.p = p
        self.rng = np.random.default_rng(cfg.seed)
        self.dt = p.dt_s
        changes = sorted(cfg.changes, key=lambda c: c.t_s)
        for c in changes:
            c.cfg.params.validate()
            if c.cfg.params.dt_s != p.dt_s or c.cfg.params.sample_period_s != p.sample_period_s:
                raise ValueError("Un cambio de configuración no puede cambiar dt ni T")
        last = changes[-1].cfg.params if changes else p
        self.n = int(last.duration_s // self.dt) + 1
        # Tramos [inicio, fin) en pasos, cada uno con su configuración
        starts = [0] + [min(self.n, max(0, int(round(c.t_s / self.dt)))) for c in changes]
        self.segments = [(a, b, c_cfg) for a, b, c_cfg in
                         zip(starts, starts[1:] + [self.n], [cfg] + [c.cfg for c in changes])]
        self.change_at = {starts[k + 1]: c for k, c in enumerate(changes)}

        # Perturbaciones precalculadas (GB añadidos en cada paso)
        self.d_rec = np.zeros(self.n)
        self.d_nonrec = np.zeros(self.n)
        self.d_deploy = np.zeros(self.n)  # GB de la imagen nueva en cada despliegue
        self.prom_up = np.ones(self.n, dtype=bool)
        self.ansible_up = np.ones(self.n, dtype=bool)
        self.scheduled: dict[int, list[AdminAction]] = {}
        for seg, (a, b, c_cfg) in enumerate(self.segments):
            self._load_segment(seg, a, b, c_cfg)
        self.prune_rng = np.random.default_rng([cfg.seed, 2])

        # Estado de la planta
        v0 = p.capacity_gb * p.initial_pct / 100.0
        self.v_rec = v0 * p.initial_reclaimable_frac
        self.v_nonrec = v0 - self.v_rec
        # Imagen en uso antes del primer despliegue: se supone del mismo tamaño que la
        # primera imagen desplegada y ya incluida en los datos no recuperables iniciales.
        deploys = self.d_deploy[self.d_deploy > 0]
        self.current_image_gb = float(deploys[0]) if deploys.size else 0.0
        self.regime: Regime | None = None

        # Estado del controlador
        self.theta = p.threshold_pct
        self.state = State.NORMAL
        self.t_pending_start = 0.0
        self.t_last_auto = -np.inf      # último prune automático solicitado
        self.u_active = False           # u(kT)
        self.block_reason: str | None = None
        self.measured = np.nan
        self.silence_until = -np.inf
        self.critical_notified = False
        self.consecutive_failures = 0
        self.job: _Job | None = None
        self.crossing_t: float | None = None  # primer muestreo por encima de theta
        self.admin_response_t: float | None = None
        self.in_outage = False

        # Salidas
        self.events: list[tuple[float, str, str]] = []
        self.dead_times: list[float] = []
        self.counts = {"prunes": 0, "escalations": 0, "outages": 0, "fires": 0}

    def _load_segment(self, seg: int, a: int, b: int, c: SimConfig) -> None:
        """Perturbaciones, fallos y acciones programadas del tramo [a, b) según su configuración."""
        if b <= a:
            return
        rec, nonrec, deploy = np.zeros(self.n), np.zeros(self.n), np.zeros(self.n)
        # Cada perturbación y el prune tienen su propio flujo aleatorio derivado de la semilla:
        # cambiar una perturbación no altera los valores aleatorios de las demás.
        for k, d in enumerate(c.disturbances):
            key = [c.seed, 1, k] if seg == 0 else [c.seed, 1, k, seg]
            d.add_to(rec, nonrec, deploy, self.dt, rng=np.random.default_rng(key))
        self.d_rec[a:b], self.d_nonrec[a:b], self.d_deploy[a:b] = rec[a:b], nonrec[a:b], deploy[a:b]
        for f in c.failures:
            i0, i1 = f.mask(self.n, self.dt)
            i0, i1 = max(i0, a), min(i1, b)
            if i1 > i0:
                if f.component == Component.PROMETHEUS:
                    self.prom_up[i0:i1] = False
                else:
                    self.ansible_up[i0:i1] = False
        for act in c.admin_actions:
            i = int(round(act.time_min * 60 / self.dt))
            if a <= i < b:
                self.scheduled.setdefault(i, []).append(act)

    def apply_change(self, t: float, change: ConfigChange) -> None:
        """Pasa a la configuración del cambio; el estado de la planta y del controlador continúa."""
        old = self.p
        self.cfg, self.p = change.cfg, change.cfg.params
        if self.p.threshold_pct != old.threshold_pct:
            self.theta = self.p.threshold_pct
        self.log(t, EV_CHANGE, change.label or "Nueva configuración desde este instante")

    # ------------------------------------------------------------------ utilidades
    @property
    def usage_pct(self) -> float:
        return 100.0 * (self.v_rec + self.v_nonrec) / self.p.capacity_gb

    def log(self, t: float, kind: str, msg: str) -> None:
        self.events.append((t, kind, msg))

    def silenced(self, t: float) -> bool:
        return t < self.silence_until

    # ------------------------------------------------------------------ planta
    def apply_disturbance(self, i: int) -> None:
        cap = self.p.capacity_gb
        add_r, add_n = self.d_rec[i], self.d_nonrec[i]
        new_image = self.d_deploy[i]
        if new_image > 0:
            # La imagen anterior deja de estar en uso: pasa a ser recuperable.
            moved = min(self.current_image_gb, self.v_nonrec)
            self.v_nonrec -= moved
            self.v_rec += moved
            add_n += new_image
            self.current_image_gb = new_image
        self.v_rec = max(0.0, self.v_rec + add_r)
        self.v_nonrec = max(0.0, self.v_nonrec + add_n)
        overflow = self.v_rec + self.v_nonrec - cap
        if overflow > 0:
            # Disco lleno: las escrituras que no caben se pierden.
            pos_r, pos_n = max(add_r, 0.0), max(add_n, 0.0)
            tot = pos_r + pos_n
            if tot > 0:
                self.v_rec -= overflow * pos_r / tot
                self.v_nonrec -= overflow * pos_n / tot
            # Por seguridad numérica
            excess = self.v_rec + self.v_nonrec - cap
            if excess > 0:
                take = min(excess, self.v_rec)
                self.v_rec -= take
                self.v_nonrec -= excess - take

    # ------------------------------------------------------------------ actuador
    def request_ansible(self, t: float, manual: bool) -> None:
        if self.job is not None:
            self.log(t, EV_INFO, "Ya hay una ejecución de Ansible en curso; petición ignorada")
            return
        exec_delay = self.rng.uniform(self.p.exec_delay_min_s, self.p.exec_delay_max_s)
        t_start = t + self.p.request_delay_s
        self.job = _Job(t, t_start, t_start + exec_delay, manual)
        origen = "manual (admin)" if manual else "automática"
        self.log(
            t,
            EV_REQUEST,
            f"u = 1 → Request Ansible ({origen}); inicio en {self.p.request_delay_s:.0f} s, "
            f"duración {exec_delay:.0f} s",
        )

    def process_job(self, i: int, t: float) -> None:
        job = self.job
        if job is None or t < job.t_finish:
            return
        self.job = None
        i_start = min(self.n - 1, int(round(job.t_start / self.dt)))
        if not self.ansible_up[i_start]:
            self.log(t, EV_ANSIBLE_FAIL, "Ansible no disponible: 'docker system prune -f' no se ejecutó")
            freed = 0.0
        else:
            eff = self.p.prune_efficiency
            v = self.p.prune_variability
            if v > 0:
                eff = min(1.0, eff * self.prune_rng.uniform(1.0 - v, 1.0 + v))
            freed = eff * self.v_rec
            self.v_rec -= freed
            self.counts["prunes"] += 1
            self.log(
                t,
                EV_EXEC,
                f"docker system prune -f: liberados {freed:.2f} GB ({100 * eff:.0f} % de lo recuperable) "
                f"→ uso {self.usage_pct:.1f} %",
            )
            if self.crossing_t is not None:
                self.dead_times.append(t - self.crossing_t)
                self.crossing_t = None

        # Verificación: Ansible informa del nuevo uso al controlador
        if self.usage_pct > self.theta:
            self.consecutive_failures += 1
            if self.consecutive_failures >= self.p.failures_to_escalate:
                self.notify_admin(
                    t,
                    f"Uso {self.usage_pct:.1f} % > θi tras el prune "
                    f"({self.consecutive_failures} fallo(s) consecutivo(s))",
                )
        else:
            self.consecutive_failures = 0

    # ------------------------------------------------------------------ lazo manual
    def notify_admin(self, t: float, reason: str) -> None:
        if self.silenced(t):
            self.log(t, EV_INFO, f"Notificación silenciada: {reason}")
            return
        self.counts["escalations"] += 1
        self.log(t, EV_ESCALATION, reason)
        pol = self.cfg.admin_policy
        if pol.enabled and pol.action != AdminActionType.NONE and self.admin_response_t is None:
            delay = self.rng.uniform(self.p.admin_delay_min_s, self.p.admin_delay_max_s)
            self.admin_response_t = t + delay
            self.log(t, EV_INFO, f"El administrador responderá en {delay / 60:.0f} min")

    def admin_act(self, t: float, action: AdminActionType, value: float, origin: str) -> None:
        if action == AdminActionType.NONE:
            return
        if action == AdminActionType.PRUNE:
            self.log(t, EV_ADMIN, f"[{origin}] Ordena limpieza manual")
            self.request_ansible(t, manual=True)
        elif action == AdminActionType.FREE_NONREC:
            freed = min(max(value, 0.0), self.v_nonrec)
            self.v_nonrec -= freed
            self.log(
                t,
                EV_ADMIN,
                f"[{origin}] Libera {freed:.2f} GB no recuperables → uso {self.usage_pct:.1f} %",
            )
        elif action == AdminActionType.SET_THRESHOLD:
            old = self.theta
            self.theta = float(np.clip(value, 0.0, 100.0))
            self.log(t, EV_ADMIN, f"[{origin}] Cambia θi de {old:.1f} % a {self.theta:.1f} %")
        elif action == AdminActionType.RAISE_THRESHOLD:
            old = self.theta
            self.theta = float(np.clip(self.theta + value, 0.0, 100.0))
            self.log(t, EV_ADMIN, f"[{origin}] Sube θi de {old:.1f} % a {self.theta:.1f} %")
        elif action == AdminActionType.SILENCE:
            self.silence_until = t + max(value, 0.0) * 60
            self.log(t, EV_ADMIN, f"[{origin}] Silencia la alerta durante {value:.0f} min")

    def process_admin(self, i: int, t: float) -> None:
        if self.admin_response_t is not None and t >= self.admin_response_t:
            self.admin_response_t = None
            pol = self.cfg.admin_policy
            # El admin mira el disco antes de actuar: por debajo de la banda estacionaria
            # (uso < θi − banda) el problema ya se ha resuelto y no hace nada.
            floor = self.theta - STEADY_BAND_PCT
            if self.usage_pct < floor:
                self.log(t, EV_ADMIN_SKIP, f"[admin simulado] Uso {self.usage_pct:.1f} % < {floor:.0f} %: "
                                           "no hace falta actuar")
            else:
                self.admin_act(t, pol.action, pol.value, "admin simulado")
        for a in self.scheduled.get(i, ()):
            self.admin_act(t, a.action, a.value, "programada")

    # ------------------------------------------------------------------ controlador
    def try_auto_prune(self, t: float, repeat: bool) -> None:
        """Envía u = 1 a Request Ansible respetando silencio y enfriamiento global."""
        if self.silenced(t):
            self._block(t, "silence", "Alerta silenciada: no se envía u = 1")
            return
        since = t - self.t_last_auto
        if since < self.p.repeat_interval_s:
            if self.u_active:
                return  # ya se envió la orden; se espera al intervalo de repetición
            remaining = (self.p.repeat_interval_s - since) / 60
            self._block(
                t,
                "cooldown",
                f"Anti-chattering: prune automático bloqueado {remaining:.0f} min más "
                f"(intervalo de repetición)",
                kind=EV_SUPPRESSED,
            )
            return
        was_blocked = self.block_reason is not None
        self.block_reason = None
        self.u_active = True
        self.t_last_auto = t
        if repeat:
            motivo = "fin del bloqueo" if was_blocked else "intervalo de repetición cumplido"
            self.log(t, EV_REPEAT, f"Alerta aún activa (uso medido {self.measured:.1f} %, {motivo}): se envía la orden")
        self.request_ansible(t, manual=False)

    def _block(self, t: float, reason: str, msg: str, kind: str = EV_INFO) -> None:
        self.u_active = False
        if self.block_reason != reason:
            self.block_reason = reason
            self.log(t, kind, msg)

    def sample_and_control(self, i: int, t: float) -> None:
        p = self.p
        if not self.prom_up[i]:
            self.measured = np.nan
            if self.state != State.NO_DATA:
                self.state = State.NO_DATA
                self.crossing_t = None
                self.u_active = False
                self.block_reason = None
                self.log(t, EV_NODATA, "Prometheus sin datos: el sistema queda en lazo abierto")
                self.notify_admin(t, "Alerta 'No data': elemento de medición caído")
            return

        self.measured = self.usage_pct
        e = self.measured - self.theta
        if self.state == State.NO_DATA:
            self.log(t, EV_DATA_BACK, "Prometheus recuperado: el lazo vuelve a estar cerrado")
        if e > 0:
            if self.crossing_t is None:
                self.crossing_t = t
            if self.state in (State.NORMAL, State.NO_DATA):
                self.state = State.PENDING
                self.t_pending_start = t
                self.log(t, EV_PENDING, f"e = {e:+.1f} %: alerta pendiente")
            if self.state == State.PENDING and t - self.t_pending_start >= p.pending_s:
                self.state = State.FIRING
                self.counts["fires"] += 1
                self.log(t, EV_FIRED, f"Grafana: e > 0 durante {p.pending_s / 60:.0f} min, uso medido {self.measured:.1f} %")
                self.try_auto_prune(t, repeat=False)
            elif self.state == State.FIRING:
                self.try_auto_prune(t, repeat=True)
        else:
            if self.state == State.FIRING:
                self.log(t, EV_RESOLVED, f"Uso medido {self.measured:.1f} % ≤ θi: alerta resuelta")
            self.state = State.NORMAL
            self.crossing_t = None
            self.consecutive_failures = 0
            self.u_active = False
            self.block_reason = None

        if self.measured >= p.critical_pct:
            if not self.critical_notified:
                self.critical_notified = True
                self.log(t, EV_CRITICAL, f"Uso medido {self.measured:.1f} % ≥ {p.critical_pct:.0f} %")
                self.notify_admin(t, f"Uso crítico ({self.measured:.1f} %)")
        else:
            self.critical_notified = False

    # ------------------------------------------------------------------ régimen
    def update_regime(self, t: float, pct: float) -> Regime:
        reg = Regime.STEADY if abs(pct - self.theta) <= STEADY_BAND_PCT else Regime.TRANSIENT
        if reg != self.regime:
            if self.regime is not None:
                nombre = "estacionario" if reg == Regime.STEADY else "transitorio"
                self.log(t, EV_REGIME, f"Uso {pct:.1f} % (θi {self.theta:.1f} % ± {STEADY_BAND_PCT:.0f}): "
                                       f"régimen {nombre}")
            self.regime = reg
        return reg

    # ------------------------------------------------------------------ bucle
    def run(self) -> SimResult:
        p, n, dt = self.p, self.n, self.dt
        steps_per_sample = p.sample_period_s // dt

        t_arr = np.arange(n) * dt
        usage = np.empty(n)
        measured = np.empty(n)
        rec = np.empty(n)
        nonrec = np.empty(n)
        u = np.empty(n, dtype=np.int8)
        state = np.empty(n, dtype=np.int8)
        theta = np.empty(n)
        ansible_running = np.zeros(n, dtype=np.int8)
        regime = np.empty(n, dtype=np.int8)
        disturbance_gb = self.d_rec + self.d_nonrec + self.d_deploy  # GB que entran en cada paso
        capacity = np.empty(n)

        for i in range(n):
            t = float(t_arr[i])
            if i in self.change_at:
                self.apply_change(t, self.change_at[i])
            self.apply_disturbance(i)
            self.process_job(i, t)
            self.process_admin(i, t)
            if i % steps_per_sample == 0:
                self.sample_and_control(i, t)

            pct = self.usage_pct
            if pct >= 100.0 - 1e-9:
                if not self.in_outage:
                    self.in_outage = True
                    self.counts["outages"] += 1
                    self.log(t, EV_OUTAGE, "Disco al 100 %: servicio caído")
            elif self.in_outage:
                self.in_outage = False
                self.log(t, EV_RECOVERED, f"Uso {pct:.1f} %: servicio recuperado")

            regime[i] = int(self.update_regime(t, pct))
            usage[i] = pct
            measured[i] = self.measured
            rec[i] = self.v_rec
            nonrec[i] = self.v_nonrec
            state[i] = int(self.state)
            u[i] = 1 if self.u_active else 0
            theta[i] = self.theta
            capacity[i] = self.p.capacity_gb
            if self.job is not None and self.job.t_start <= t:
                ansible_running[i] = 1

        ts = pd.DataFrame(
            {
                "t_s": t_arr,
                "usage_pct": usage,
                "measured_pct": measured,
                "rec_gb": rec,
                "nonrec_gb": nonrec,
                "nonrec_pct": 100.0 * nonrec / capacity,
                "capacity_gb": capacity,
                "u": u,
                "state": state,
                "theta_pct": theta,
                "error_pct": measured - theta,
                "disturbance_gb": disturbance_gb,
                "ansible_running": ansible_running,
                "regime": regime,
                "prom_up": self.prom_up.astype(np.int8),
                "ansible_up": self.ansible_up.astype(np.int8),
            }
        )
        events = pd.DataFrame(self.events, columns=["t_s", "tipo", "mensaje"])
        above = usage > theta
        metrics = {
            "max_usage_pct": float(usage.max()),
            "time_above_threshold_s": float(above.sum() * dt),
            "prunes": self.counts["prunes"],
            "escalations": self.counts["escalations"],
            "fires": self.counts["fires"],
            "time_steady_s": float((regime == Regime.STEADY).sum() * dt),
            "time_transient_s": float((regime == Regime.TRANSIENT).sum() * dt),
            "outages": self.counts["outages"],
            "time_in_outage_s": float((usage >= 100.0 - 1e-9).sum() * dt),
            "dead_time_mean_s": float(np.mean(self.dead_times)) if self.dead_times else None,
            "dead_time_max_s": float(np.max(self.dead_times)) if self.dead_times else None,
        }
        return SimResult(ts, events, metrics, list(self.dead_times))


def simulate(cfg: SimConfig) -> SimResult:
    """Ejecuta la simulación completa y devuelve series temporales, eventos y métricas."""
    return _Simulator(cfg).run()
