"""Dashboard Streamlit: simulación del control de espacio en disco de una VM Docker.

Ejecutar con:  streamlit run app.py
"""
from __future__ import annotations

import random
import time

import pandas as pd
import streamlit as st

import alerts
from charts import decimate, failure_intervals, regime_intervals, signal_bins, signal_figures, usage_figure
from playback import advance, in_window, slow_windows
from sim import (
    AdminActionType,
    AdminPolicy,
    Component,
    ConfigChange,
    DisturbanceProfile,
    Failure,
    Params,
    SCENARIOS,
    Regime,
    Scenario,
    SimConfig,
    State,
    simulate,
)
from sim.params import STEADY_BAND_PCT

st.set_page_config(page_title="Control de disco Docker", page_icon="💽", layout="wide")

MAX_TOASTS = 3  # notificaciones emergentes por fotograma (el resto se resume)
FRAME_S = 0.2  # intervalo de refresco de la animación (s reales)
PLOT_POINTS = 1000  # puntos de la gráfica (se conservan picos y bajadas)
SPEEDS = {"1 min/s": 60, "10 min/s": 600, "1 h/s": 3600, "6 h/s": 6 * 3600, "1 día/s": 86400}
STATE_LABELS = {State.NO_DATA: "SIN DATOS", State.NORMAL: "NORMAL", State.PENDING: "PENDIENTE",
                State.FIRING: "DISPARADA"}
P, D = Params(), DisturbanceProfile()


def fmt_clock(t_s: float) -> str:
    t = int(t_s)
    d, h, m = t // 86400, (t % 86400) // 3600, (t % 3600) // 60
    s = t % 60
    return f"día {d} · {h:02d}:{m:02d}:{s:02d}" if d else f"{h:02d}:{m:02d}:{s:02d}"

# ----------------------------------------------------------------- barra lateral
st.sidebar.title("💽 Parámetros")

with st.sidebar.expander("Sistema", expanded=True):
    capacity = st.number_input("Capacidad del disco de la VM (GB)", 1.0, 10000.0, P.capacity_gb, 10.0,
                               key="capacity")
    threshold = st.slider("Set point θi (%)", 10.0, 99.0, P.threshold_pct, 0.5, key="threshold",
                          help="Uso máximo permitido. Estacionario si el uso está a ±5 puntos de θi.")

with st.sidebar.expander("Controlador y Ansible", expanded=True):
    pending_min = st.number_input("Periodo pending de Grafana (min)", 0, 240, P.pending_s // 60, 1, key="pending_min",
                                  help="e > 0 debe mantenerse este tiempo antes de disparar la alerta.")
    ignore_min = st.number_input("Tiempo que se ignora la alerta (min)", 0, 7 * 24 * 60,
                                 P.repeat_interval_s // 60, 15, key="ignore_min",
                                 help="Tras un prune automático no se lanza otro hasta que pase este tiempo.")
    prune_eff = st.slider("Eficiencia del prune (% de lo recuperable que libera)", 0, 100,
                          int(round(P.prune_efficiency * 100)), 5, key="prune_eff",
                          help="Cada prune libera este % de los datos recuperables (imágenes viejas, "
                               "contenedores parados, caché de builds); nunca los no recuperables. "
                               "Valor medio: es aleatorio entre x·(1 − v) y x·(1 + v) (máx. 100 %), con v la "
                               "variabilidad de *Aleatoriedad*, aunque *Perturbaciones aleatorias* esté "
                               "desactivado.")

with st.sidebar.expander("Perturbaciones (GB que entran)", expanded=True):
    st.caption("Cantidad 0 o periodo 0 = desactivada.")
    c1, c2 = st.columns(2)
    deploy_gb = c1.number_input("Despliegues (GB)", 0.0, 1000.0, D.deploy_gb, 0.5, key="deploy_gb",
                                help="Imagen nueva en uso; la anterior pasa a recuperable.")
    deploy_every = c2.number_input("cada (min)", 0.0, 10080.0, D.deploy_every_min, 5.0, key="dep_every")
    logs = st.number_input("Logs sin rotación (GB/min, no recuperable)", 0.0, 100.0, D.logs_gb_per_min,
                           0.001, format="%.3f", key="logs")
    c1, c2 = st.columns(2)
    build_gb = c1.number_input("Builds (GB, recuperable)", 0.0, 1000.0, D.build_gb, 0.5, key="build_gb")
    build_every = c2.number_input("cada (min)", 0.0, 10080.0, D.build_every_min, 5.0, key="build_every")
    volume = st.number_input("Volúmenes/BD (GB/min, no recuperable)", 0.0, 100.0, D.volume_gb_per_min,
                             0.001, format="%.3f", key="volume", help="Satura Ansible: el prune no puede borrarlo.")
    c1, c2 = st.columns(2)
    temp_gb = c1.number_input("Temporales (GB, no recup.)", 0.0, 1000.0, D.temp_gb, 0.5, key="temp_gb")
    temp_every = c2.number_input("cada (min)", 0.0, 10080.0, D.temp_every_min, 5.0, key="temp_every")
    temp_life = st.number_input("Temporales: se borran a los (min)", 0.0, 10080.0, D.temp_life_min, 1.0,
                                key="temp_life", help="Cada escalón de temporales desaparece solo este tiempo "
                                                      "después. 0 = nunca se borran.")

with st.sidebar.expander("Estado inicial", expanded=False):
    initial = st.slider("Uso inicial (%)", 0.0, 100.0, P.initial_pct, 0.5, key="initial")
    rec_pct = st.slider("Parte recuperable del uso inicial (%)", 0, 100,
                        int(round(P.initial_reclaimable_frac * 100)), 5, key="rec_pct")

# Acciones del administrador simulado: etiqueta -> (tipo, unidad del valor, valor por defecto)
ADMIN_ACTIONS = {
    "Liberar GB no recuperables (rotar logs / archivar BD)": (AdminActionType.FREE_NONREC, "GB", 20.0),
    "Ordenar una limpieza manual (prune)": (AdminActionType.PRUNE, None, 0.0),
    "Subir el set point": (AdminActionType.RAISE_THRESHOLD, "puntos", 5.0),
    "Silenciar las alertas": (AdminActionType.SILENCE, "min", 120.0),
}

with st.sidebar.expander("Perturbaciones internas", expanded=False):
    st.caption("Prometheus caído: lazo abierto y alerta *No data*. Ansible caído: el controlador "
               "dispara pero no se libera espacio.")
    failures = []
    for comp, label, key in ((Component.PROMETHEUS, "Prometheus caído", "prom"),
                             (Component.ANSIBLE, "Ansible caído", "ans")):
        on = st.checkbox(label, key=f"{key}_on")
        c1, c2 = st.columns(2)
        f0 = c1.number_input("desde (min)", 0, 30 * 24 * 60, 60, 10, key=f"{key}_from", disabled=not on)
        f1 = c2.number_input("hasta (min)", 0, 30 * 24 * 60, 600, 10, key=f"{key}_to", disabled=not on)
        if on and f1 > f0:
            failures.append(Failure(comp, float(f0), float(f1)))

with st.sidebar.expander("Administrador (lazo manual)", expanded=False):
    admin_on = st.checkbox("Administrador simulado activo", value=True, key="admin_on",
                           help="Responde a cada notificación tras un retardo aleatorio con la acción elegida.")
    admin_label = st.selectbox("Acción al recibir una notificación", list(ADMIN_ACTIONS), key="admin_action",
                               disabled=not admin_on)
    a_type, a_unit, a_default = ADMIN_ACTIONS[admin_label]
    admin_value = 0.0
    if a_unit:
        admin_value = st.number_input(f"Valor ({a_unit})", 0.0, 10000.0, a_default, 1.0,
                                      key=f"admin_value_{a_type.name}", disabled=not admin_on)
    c1, c2 = st.columns(2)
    adm_min = c1.number_input("Retardo mín (min)", 0, 24 * 60, P.admin_delay_min_s // 60, 5, key="adm_min",
                              disabled=not admin_on)
    adm_max = c2.number_input("Retardo máx (min)", 0, 24 * 60, P.admin_delay_max_s // 60, 5, key="adm_max",
                              disabled=not admin_on)


def new_seed() -> None:
    st.session_state["seed"] = random.randint(0, 99_999)
    st.session_state["force_run"] = True


with st.sidebar.expander("Aleatoriedad", expanded=True):
    random_on = st.checkbox("Perturbaciones aleatorias", value=True, key="random_on",
                            help="Tamaño e intervalo de los escalones y ritmo de las rampas varían alrededor "
                                 "del valor configurado. Desactivado: perturbaciones exactas. "
                                 "Los GB del prune son siempre aleatorios.")
    variability = st.slider("Variabilidad (± %)", 0, 100, 30, 5, key="variability",
                            help="Cada valor se elige al azar entre valor·(1 − v) y valor·(1 + v). "
                                 "Se aplica siempre a los GB del prune y, si la casilla está activada, "
                                 "a las perturbaciones.")
    c1, c2 = st.columns([3, 1], vertical_alignment="bottom")
    seed = c1.number_input("Semilla", 0, 99_999, 1, key="seed",
                           help="La misma semilla da la misma simulación (para comparar cambios de parámetros).")
    c2.button("🎲", on_click=new_seed, help="Nueva semilla aleatoria y volver a simular", width="stretch")

prune_v = variability / 100.0             # GB del prune: siempre aleatorios
v = prune_v if random_on else 0.0          # perturbaciones: solo con la casilla activada
duration_h = st.sidebar.number_input("Duración simulada (h)", 1, 30 * 24, P.duration_s // 3600, 1,
                                     key="duration_h")
run_clicked = st.sidebar.button("▶ Simular", type="primary", width="stretch")

# ----------------------------------------------------------------- configuración
try:
    params = Params(
        capacity_gb=float(capacity),
        threshold_pct=float(threshold),
        pending_s=int(pending_min) * 60,
        repeat_interval_s=int(ignore_min) * 60,
        prune_efficiency=prune_eff / 100.0,
        prune_variability=prune_v,
        initial_pct=float(initial),
        initial_reclaimable_frac=rec_pct / 100.0,
        duration_s=int(duration_h) * 3600,
        admin_delay_min_s=int(adm_min) * 60,
        admin_delay_max_s=int(adm_max) * 60,
    )
    params.validate()
except ValueError as exc:
    st.error(f"Parámetros no válidos: {exc}")
    st.stop()

profile = DisturbanceProfile(deploy_gb, deploy_every, logs, build_gb, build_every, volume, temp_gb, temp_every,
                             temp_life)
policy = AdminPolicy(admin_on, a_type, float(admin_value))
cfg = SimConfig(params, profile.to_disturbances(v), failures=tuple(failures), admin_policy=policy, seed=int(seed))

# ----------------------------------------------------------------- cambios en pausa
# Con la simulación en pausa, cualquier cambio de la barra lateral se aplica desde el instante
# actual: lo anterior no cambia y la simulación continúa con la nueva configuración.
ss = st.session_state
INITIAL_KEYS = ("initial", "rec_pct")  # el estado inicial solo tiene sentido en t = 0
KEY_LABELS = {
    "capacity": "Capacidad (GB)", "threshold": "θi (%)", "pending_min": "Pending (min)",
    "ignore_min": "Tiempo que se ignora la alerta (min)", "prune_eff": "Eficiencia del prune (%)",
    "deploy_gb": "Despliegues (GB)", "dep_every": "Despliegues cada (min)", "logs": "Logs (GB/min)",
    "build_gb": "Builds (GB)", "build_every": "Builds cada (min)", "volume": "Volúmenes/BD (GB/min)",
    "temp_gb": "Temporales (GB)", "temp_every": "Temporales cada (min)", "temp_life": "Temporales se borran a los (min)",
    "initial": "Uso inicial (%)",
    "rec_pct": "Parte recuperable (%)", "prom_on": "Prometheus caído", "prom_from": "Prometheus caído desde",
    "prom_to": "Prometheus caído hasta", "ans_on": "Ansible caído", "ans_from": "Ansible caído desde",
    "ans_to": "Ansible caído hasta", "admin_on": "Admin activo", "admin_action": "Acción del admin",
    "adm_min": "Retardo admin mín", "adm_max": "Retardo admin máx", "random_on": "Perturbaciones aleatorias",
    "variability": "Variabilidad (%)", "seed": "Semilla", "duration_h": "Duración (h)",
}


def widget_snapshot() -> dict:
    """Valores actuales de la barra lateral (para detectar cambios y para deshacerlos)."""
    keys = list(KEY_LABELS) + [k for k in ss if str(k).startswith("admin_value_")]
    return {k: ss[k] for k in keys if k in ss}


def live(snap: dict) -> dict:
    return {k: val for k, val in snap.items() if k not in INITIAL_KEYS}


def describe(old: dict, new: dict) -> str:
    def fmt(x) -> str:
        return ("sí" if x else "no") if isinstance(x, bool) else f"{x:g}" if isinstance(x, float) else str(x)
    parts = [f"{KEY_LABELS.get(k, 'Valor acción admin')}: {fmt(old.get(k))} → {fmt(new[k])}"
             for k in new if k not in INITIAL_KEYS and old.get(k) != new[k]]
    return "; ".join(parts) or "Nueva configuración"


def run_simulation(base: SimConfig, changes: list[dict]) -> None:
    full = SimConfig(base.params, base.disturbances, base.failures, base.admin_policy, base.admin_actions,
                     base.seed, changes=tuple(ConfigChange(c["t_s"], c["cfg"], c["label"]) for c in changes))
    with st.spinner("Simulando…"):
        res = simulate(full)
    ss["result"], ss["cfg_run"], ss["ts_plot"] = res, full, decimate(res.timeseries, PLOT_POINTS)
    ss["base_cfg"], ss["changes"] = base, changes
    ss["params_last"] = changes[-1]["cfg"].params if changes else base.params
    ss["slow_windows"] = slow_windows(res.timeseries)
    ss["markers"] = alerts.markers(res.events, res.timeseries, base.params.dt_s)
    ss["transient"] = regime_intervals(res.timeseries)
    ss["failures"] = failure_intervals(res.timeseries)
    ss["bins"] = signal_bins(res.timeseries, PLOT_POINTS)


def restart_with(base: SimConfig, snap: dict) -> None:
    run_simulation(base, [])
    ss["base_snap"] = snap
    ss["toast_from"] = 0.0
    ss["cursor_min"], ss["playing"], ss["cursor_exact_s"] = 0, False, 0.0


def applied_snap(t_s: float | None = None) -> dict:
    """Barra lateral en vigor en `t_s` (por defecto, la del último cambio)."""
    snaps = [c["snap"] for c in ss["changes"] if t_s is None or c["t_s"] <= t_s]
    return snaps[-1] if snaps else ss["base_snap"]


def undo_change() -> None:
    """Quita el último cambio y devuelve la barra lateral a los valores anteriores."""
    ss["changes"] = ss["changes"][:-1]
    for k, val in applied_snap().items():
        if ss.get(k) != val:
            ss[k] = val
    ss["resimulate"] = True


snap = widget_snapshot()
if run_clicked or ss.pop("force_run", False) or "result" not in ss:
    restart_with(cfg, snap)
elif ss.pop("resimulate", False):
    run_simulation(ss["base_cfg"], ss["changes"])
    end = ss["params_last"].duration_s // 60
    ss["cursor_min"] = min(ss["cursor_min"], end)
    ss["cursor_exact_s"] = ss["cursor_min"] * 60.0
elif live(snap) != live(applied_snap()):
    t_change = ss["cursor_min"] * 60.0
    if ss["playing"]:
        st.info("Pausa la reproducción para aplicar los cambios desde el instante actual "
                "(o pulsa **▶ Simular** para empezar de nuevo).")
    elif t_change == 0:
        restart_with(cfg, snap)
    elif params.duration_s <= t_change:
        st.error("La duración simulada debe ser mayor que el instante actual para aplicar el cambio.")
    else:
        new_cfg = SimConfig(params, profile.to_disturbances(v, origin_min=t_change / 60),
                            failures=tuple(failures), admin_policy=policy, seed=int(seed))
        # Un cambio en un instante anterior descarta los cambios posteriores.
        kept = [c for c in ss["changes"] if c["t_s"] < t_change]
        label = describe(applied_snap(t_change), snap)
        run_simulation(ss["base_cfg"], kept + [{"t_s": t_change, "cfg": new_cfg, "label": label, "snap": snap}])
        ss["toast_from"] = t_change
        st.toast(f"**Cambio aplicado** desde {t_change / 60:.0f} min  \n{label}", icon="🔧")
elif {k: snap.get(k) for k in INITIAL_KEYS} != {k: applied_snap().get(k) for k in INITIAL_KEYS}:
    st.info("El estado inicial solo se aplica al empezar: pulsa **▶ Simular** o vuelve a t = 0.")

cfg_run: SimConfig = ss["cfg_run"]
end_min = ss["params_last"].duration_s // 60


# ----------------------------------------------------------------- controles de reproducción
def toggle_play() -> None:
    if not ss["playing"] and ss["cursor_min"] >= end_min:
        ss["cursor_min"] = 0  # al terminar, ▶ vuelve a empezar
    ss["playing"] = not ss["playing"]
    ss["last_tick"] = time.monotonic()
    ss["cursor_exact_s"] = ss["cursor_min"] * 60.0


def restart() -> None:
    ss["cursor_min"], ss["playing"], ss["cursor_exact_s"] = 0, False, 0.0


st.title("Control de espacio en disco de una VM Docker")
st.caption("node-exporter → Prometheus → Grafana (on-off con periodo pending) → Request Ansible → "
           "`docker system prune -f`")

st.caption("En pausa, cualquier cambio de la barra lateral se aplica **desde el instante actual** y la "
           "simulación continúa con la nueva configuración (línea discontinua 🔧 en las gráficas).")


# ----------------------------------------------------------------- escenarios predefinidos
CUSTOM = "Personalizado"
ADMIN_LABEL = {a_type: label for label, (a_type, _, _) in ADMIN_ACTIONS.items()}


def preset_values(sc: Scenario) -> dict:
    """Valores de la barra lateral de un escenario; lo que el escenario no fija vuelve al defecto.

    La sección *Aleatoriedad* (casilla, variabilidad y semilla) no se toca.
    """
    pr, pol = sc.profile, sc.admin_policy
    fail = {f.component: f for f in sc.failures}
    vals = {
        "capacity": P.capacity_gb, "threshold": P.threshold_pct, "pending_min": P.pending_s // 60,
        "ignore_min": P.repeat_interval_s // 60, "prune_eff": int(round(P.prune_efficiency * 100)),
        "deploy_gb": pr.deploy_gb, "dep_every": pr.deploy_every_min, "logs": pr.logs_gb_per_min,
        "build_gb": pr.build_gb, "build_every": pr.build_every_min, "volume": pr.volume_gb_per_min,
        "temp_gb": pr.temp_gb, "temp_every": pr.temp_every_min, "temp_life": pr.temp_life_min,
        "initial": sc.initial_pct, "rec_pct": int(round(sc.initial_reclaimable_frac * 100)),
        "admin_on": pol.enabled, "admin_action": ADMIN_LABEL[pol.action],
        f"admin_value_{pol.action.name}": float(pol.value),
        "adm_min": P.admin_delay_min_s // 60, "adm_max": P.admin_delay_max_s // 60,
        "duration_h": sc.duration_h,
    }
    for comp, key in ((Component.PROMETHEUS, "prom"), (Component.ANSIBLE, "ans")):
        f = fail.get(comp)
        vals[f"{key}_on"] = f is not None
        vals[f"{key}_from"] = int(f.start_min) if f else 60
        vals[f"{key}_to"] = int(f.end_min) if f else 600
    return vals


def load_scenario() -> None:
    sc = next((s for s in SCENARIOS.values() if s.name == ss["scenario"]), None)
    if sc is None:
        return  # Personalizado: se queda la barra lateral como está
    for k, val in preset_values(sc).items():
        if ss.get(k) != val:
            ss[k] = val
    ss["force_run"] = True  # un escenario siempre empieza de cero


names = [CUSTOM] + [s.name for s in SCENARIOS.values()]
c_sc, c_desc = st.columns([2, 5], vertical_alignment="top")
choice = c_sc.selectbox("Escenario predefinido", names, key="scenario", on_change=load_scenario,
                        help="Carga en la barra lateral la configuración del escenario y simula desde t = 0. "
                             "Después se puede cambiar cualquier valor.")
if choice != CUSTOM:
    sc = next(s for s in SCENARIOS.values() if s.name == choice)
    modified = any(ss.get(k) != val for k, val in preset_values(sc).items())
    c_desc.info(sc.description + ("  \n*Has cambiado valores del escenario.*" if modified else ""))

c_play, c_restart, c_speed, c_slow, c_undo = st.columns([1, 1, 2, 3, 2], vertical_alignment="bottom")
c_play.button("⏸ Pausa" if ss["playing"] else "▶ Reproducir", on_click=toggle_play, width="stretch")
c_restart.button("⏮ Reiniciar", on_click=restart, width="stretch")
speed_label = c_speed.selectbox("Velocidad (tiempo simulado por segundo)", list(SPEEDS), index=2, key="speed")
slow_on = c_slow.checkbox("Cámara lenta en cada prune (1 min/s)", value=True, key="slow_on",
                          help="Al actuar el controlador (u = 1) la reproducción baja a 1 min/s hasta que "
                               "termina el prune, y luego vuelve a la velocidad elegida.")
n_changes = len(ss["changes"])
c_undo.button(f"↩ Deshacer último cambio ({n_changes})", on_click=undo_change, disabled=not n_changes,
              width="stretch", help="Quita el último cambio aplicado en pausa y restaura la barra lateral.")


# ----------------------------------------------------------------- reproducción
def notify(t0: float, t1: float) -> None:
    """Notificaciones emergentes de los eventos que la reproducción acaba de pasar."""
    new = alerts.toasts_between(ss["result"].events, t0, t1)
    for _, e in new.head(MAX_TOASTS).iterrows():
        sty = alerts.EVENT_STYLES[e["tipo"]]
        st.toast(f"**{sty.label}** · {fmt_clock(e['t_s'])}  \n{e['mensaje']}", icon=sty.icon)
    if len(new) > MAX_TOASTS:
        st.toast(f"… y {len(new) - MAX_TOASTS} eventos más", icon="➕")


@st.fragment(run_every=FRAME_S if ss["playing"] else None)
def player() -> None:
    if ss["playing"]:
        now = time.monotonic()
        # Si el usuario ha movido el slider durante la reproducción, se continúa desde ahí.
        if int(ss["cursor_exact_s"] // 60) != ss["cursor_min"]:
            ss["cursor_exact_s"] = ss["cursor_min"] * 60.0
        ss["cursor_exact_s"], _ = advance(ss["cursor_exact_s"], now - ss["last_tick"], SPEEDS[speed_label],
                                          ss["slow_windows"], slow_on)
        ss["last_tick"] = now
        finished = ss["cursor_exact_s"] >= end_min * 60
        if finished:
            ss["cursor_exact_s"] = end_min * 60.0
        notify(ss["toast_from"], ss["cursor_exact_s"])
        ss["toast_from"] = ss["cursor_exact_s"]
        if finished:
            ss["cursor_min"], ss["playing"] = end_min, False
            st.rerun()  # rerun completo para detener el temporizador del fragmento
        ss["cursor_min"] = int(ss["cursor_exact_s"] // 60)

    st.slider("Instante (min)", 0, end_min, key="cursor_min", format="%d min")
    # Mientras se reproduce se usa el cursor exacto (en segundos) para que la cámara lenta se vea fluida.
    cursor_s = ss["cursor_exact_s"] if ss["playing"] else ss["cursor_min"] * 60.0
    if not ss["playing"]:
        ss["toast_from"] = cursor_s  # al mover el slider en pausa no se notifica lo saltado
    res = ss["result"]
    full = res.timeseries
    i = min(len(full) - 1, int(cursor_s // cfg_run.params.dt_s))
    row = full.iloc[i]
    if ss["playing"] and slow_on and in_window(cursor_s, ss["slow_windows"]):
        st.markdown(":orange-badge[🐢 Cámara lenta · 1 min/s]")

    # Insignia de régimen (estacionario si |uso − θi| <= banda)
    steady_share = 100.0 * float((full["regime"].to_numpy()[: i + 1] == Regime.STEADY).mean())
    lo, hi = row["theta_pct"] - STEADY_BAND_PCT, row["theta_pct"] + STEADY_BAND_PCT
    detail = (f"uso {row['usage_pct']:.1f} %, zona estacionaria {lo:.0f}-{hi:.0f} % · "
              f"{steady_share:.0f} % del tiempo en estacionario hasta ahora")
    if int(row["regime"]) == Regime.STEADY:
        st.success(f"### 🟢 ESTACIONARIO\n{detail}")
    else:
        st.warning(f"### 🟠 TRANSITORIO\n{detail}")

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Tiempo simulado", fmt_clock(cursor_s))
    m2.metric("Uso del disco", f"{row['usage_pct']:.1f} %")
    m3.metric("GB usados", f"{row['rec_gb'] + row['nonrec_gb']:.1f} GB",
              help="Recuperable / no recuperable")
    m3.caption(f"recuperable {row['rec_gb']:.1f} · no recuperable {row['nonrec_gb']:.1f}")
    m4.metric("Controlador (Grafana)", STATE_LABELS[State(int(row['state']))])
    status = [f"u = {int(row['u'])}"]
    if row["ansible_running"]:
        status.append("Ansible ejecutándose")
    if not row["prom_up"]:
        status.append(":red[Prometheus caído]")
    if not row["ansible_up"]:
        status.append(":red[Ansible caído]")
    m4.caption(" · ".join(status))

    for col, (label, (n, total)) in zip(st.columns(4), alerts.counts(res.events, cursor_s).items()):
        col.metric(label, f"{n} / {total}", help=alerts.COUNTER_HELP[label] + " (hasta el instante / total)")

    # Puntos reducidos hasta el cursor + el punto exacto del instante actual
    tsp = ss["ts_plot"]
    drawn = pd.concat([tsp[tsp["t_s"] < cursor_s], full.iloc[[i]]])
    p_plot = ss["params_last"]
    change_ts = [c["t_s"] for c in ss["changes"]]
    st.plotly_chart(usage_figure(drawn, p_plot, cursor_s, ss["markers"], ss["transient"],
                                 ss["failures"], change_ts), width="stretch",
                    key="usage_chart")

    st.subheader("Señales del lazo")
    sig = signal_figures(drawn, ss["bins"], p_plot, cursor_s, change_ts)
    for row_figs in (sig[0:2], sig[2:4], sig[4:6]):
        for col, fig in zip(st.columns(2), row_figs):
            col.plotly_chart(fig, width="stretch", key=f"signal_{fig.layout.uirevision}")

    st.subheader("Últimos eventos")
    rec = alerts.recent(res.events, cursor_s)
    if rec.empty:
        st.caption("Todavía no hay eventos.")
    for _, e in rec.iterrows():
        sty = alerts.EVENT_STYLES[e["tipo"]]
        st.markdown(f"`{fmt_clock(e['t_s'])}` {sty.icon} **{sty.label}** — {e['mensaje']}")


player()
st.caption("Zona gris: datos no recuperables (el prune no puede borrarlos). Zona azul clara: datos "
           "recuperables. Si el suelo gris sube con el tiempo, Ansible se acerca a la saturación.")
