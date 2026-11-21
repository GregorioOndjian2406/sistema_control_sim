"""Interfaz Streamlit: simulación del control de espacio en disco de una VM Docker.

Ejecutar con:  streamlit run app.py
"""
from __future__ import annotations

import math

import pandas as pd
import streamlit as st

from charts import build_figure
from sim import (
    SCENARIOS,
    AdminAction,
    AdminActionType,
    AdminPolicy,
    Component,
    Disturbance,
    DistKind,
    Failure,
    Params,
    SimConfig,
    simulate,
)

st.set_page_config(page_title="Control de disco Docker", page_icon="💽", layout="wide")

ACTION_LABELS = [a.value for a in AdminActionType]
KIND_LABELS = [k.value for k in DistKind]
COMP_LABELS = [c.value for c in Component]
CLASS_REC, CLASS_NONREC = "recuperable", "no recuperable"


def fmt_time(t_s: float) -> str:
    t = int(round(t_s))
    return f"{t // 3600:02d}:{(t % 3600) // 60:02d}:{t % 60:02d}"


def fmt_duration(t_s: float | None) -> str:
    if t_s is None:
        return "—"
    return f"{t_s / 60:.1f} min" if t_s < 3600 else f"{t_s / 3600:.2f} h"


def _num(v, default=None):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return default
    return default if math.isnan(f) else f


# ----------------------------------------------------------------- conversión tablas <-> modelo
def disturbances_to_df(ds) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "descripción": d.label,
                "tipo": d.kind.value,
                "clase": CLASS_REC if d.reclaimable else CLASS_NONREC,
                "inicio (min)": d.start_min,
                "fin (min)": d.end_min,
                "cantidad (GB | GB/min)": d.amount,
                "repetir cada (min)": d.every_min,
            }
            for d in ds
        ],
        columns=["descripción", "tipo", "clase", "inicio (min)", "fin (min)",
                 "cantidad (GB | GB/min)", "repetir cada (min)"],
    )


def df_to_disturbances(df: pd.DataFrame) -> tuple[Disturbance, ...]:
    out = []
    for _, r in df.iterrows():
        start, amount = _num(r["inicio (min)"]), _num(r["cantidad (GB | GB/min)"])
        if start is None or amount is None or r["tipo"] not in KIND_LABELS:
            continue
        out.append(
            Disturbance(
                kind=DistKind(r["tipo"]),
                start_min=start,
                amount=amount,
                reclaimable=r["clase"] == CLASS_REC,
                end_min=_num(r["fin (min)"]),
                every_min=_num(r["repetir cada (min)"], 0.0),
                label=str(r["descripción"] or ""),
            )
        )
    return tuple(out)


def failures_to_df(fs) -> pd.DataFrame:
    return pd.DataFrame(
        [{"componente": f.component.value, "inicio (min)": f.start_min, "fin (min)": f.end_min} for f in fs],
        columns=["componente", "inicio (min)", "fin (min)"],
    )


def df_to_failures(df: pd.DataFrame) -> tuple[Failure, ...]:
    out = []
    for _, r in df.iterrows():
        a, b = _num(r["inicio (min)"]), _num(r["fin (min)"])
        if a is None or b is None or r["componente"] not in COMP_LABELS:
            continue
        out.append(Failure(Component(r["componente"]), a, b))
    return tuple(out)


def df_to_admin_actions(df: pd.DataFrame) -> tuple[AdminAction, ...]:
    out = []
    for _, r in df.iterrows():
        t = _num(r["tiempo (min)"])
        if t is None or r["acción"] not in ACTION_LABELS:
            continue
        out.append(AdminAction(t, AdminActionType(r["acción"]), _num(r["valor"], 0.0)))
    return tuple(out)


# ----------------------------------------------------------------- barra lateral
st.sidebar.title("💽 Simulación")
scen_key = st.sidebar.selectbox(
    "Escenario", list(SCENARIOS), format_func=lambda k: SCENARIOS[k].name, key="scenario"
)
sc = SCENARIOS[scen_key]
st.sidebar.caption(sc.description)
k = f"{scen_key}_"  # prefijo de claves: al cambiar de escenario se cargan sus valores por defecto

duration_min = st.sidebar.number_input("Duración (min)", 10, 7 * 24 * 60, int(sc.duration_min), 10, key=k + "dur")
seed = st.sidebar.number_input("Semilla aleatoria", 0, 10**6, 1, key=k + "seed",
                               help="Fija los retardos aleatorios de Ansible y del administrador.")

d = Params()
with st.sidebar.expander("Parámetros del sistema", expanded=False):
    capacity = st.number_input("Capacidad del disco (GB)", 1.0, 10000.0, d.capacity_gb, 10.0, key=k + "cap")
    initial = st.slider("Uso inicial (%)", 0.0, 100.0, sc.initial_pct, 0.5, key=k + "ini")
    rec_frac = st.slider("Fracción recuperable del uso inicial", 0.0, 1.0, sc.initial_reclaimable_frac, 0.05,
                         key=k + "recf")
    threshold = st.slider("Umbral θi (%)", 0.0, 100.0, d.threshold_pct, 0.5, key=k + "thr")
    observation = st.slider("Umbral de observación (%)", 0.0, 100.0, d.observation_pct, 0.5, key=k + "obs")
    critical = st.slider("Umbral crítico (%)", 0.0, 100.0, d.critical_pct, 0.5, key=k + "crit")
    sample = st.number_input("Periodo de muestreo / evaluación T (s)", 1, 600, d.sample_period_s, key=k + "T")
    pending = st.number_input("Periodo pending de Grafana (s)", 0, 4 * 3600, d.pending_s, 60, key=k + "pend")
    req = st.number_input("Retardo Request Ansible (s)", 0, 3600, d.request_delay_s, key=k + "req")
    c1, c2 = st.columns(2)
    ex_min = c1.number_input("Ejecución Ansible mín (s)", 0, 3600, d.exec_delay_min_s, key=k + "exmin")
    ex_max = c2.number_input("Ejecución Ansible máx (s)", 0, 3600, d.exec_delay_max_s, key=k + "exmax")
    prune_gb = st.number_input("GB que elimina el prune (máx., limitado a lo recuperable)", 0.0, 10000.0,
                               d.prune_gb, 1.0, key=k + "prgb")
    repeat_min = st.number_input("Tiempo que se ignora la alerta entre prunes (min)", 0, 48 * 60,
                                 d.repeat_interval_s // 60, 15, key=k + "rep")
    fails = st.number_input("Prunes fallidos consecutivos antes de escalar", 1, 10, d.failures_to_escalate,
                            key=k + "fails")

with st.sidebar.expander("Lazo manual (administrador)", expanded=False):
    pol = sc.admin_policy
    admin_on = st.checkbox("Administrador simulado activo", pol.enabled, key=k + "adm_on")
    admin_action = st.selectbox("Acción al recibir una notificación", ACTION_LABELS,
                                ACTION_LABELS.index(pol.action.value), key=k + "adm_act")
    admin_value = st.number_input("Valor de la acción (GB, % o min según la acción)", 0.0, 10000.0,
                                  float(pol.value), 1.0, key=k + "adm_val")
    c1, c2 = st.columns(2)
    adm_min = c1.number_input("Retardo mín (min)", 0, 24 * 60, d.admin_delay_min_s // 60, key=k + "admmin")
    adm_max = c2.number_input("Retardo máx (min)", 0, 24 * 60, d.admin_delay_max_s // 60, key=k + "admmax")

run_clicked = st.sidebar.button("▶ Simular", type="primary", width="stretch")

# ----------------------------------------------------------------- pestañas
st.title("Control de espacio en disco de una VM Docker")
st.caption(
    "Lazo cerrado con realimentación negativa: node-exporter → Prometheus → Grafana (on-off con "
    "temporizador) → Request Ansible → `docker system prune -f`, más un lazo manual con el administrador."
)
tab_res, tab_dist, tab_fail, tab_admin, tab_diag = st.tabs(
    ["📈 Resultados", "🌊 Perturbaciones", "⚠️ Fallos internos", "🧑‍💻 Acciones del admin", "🧩 Diagrama de bloques"]
)

with tab_dist:
    st.markdown(
        "Perturbaciones externas que entran en el punto suma. **Escalón**: suma *cantidad* GB en *inicio* "
        "(se repite cada *repetir cada* min hasta *fin*, 0 = una vez; admite valores negativos). "
        "**Rampa**: suma *cantidad* GB/min entre *inicio* y *fin* (vacío = hasta el final)."
    )
    dist_df = st.data_editor(
        disturbances_to_df(sc.disturbances),
        num_rows="dynamic",
        width="stretch",
        key=k + "dist",
        column_config={
            "tipo": st.column_config.SelectboxColumn(options=KIND_LABELS, required=True),
            "clase": st.column_config.SelectboxColumn(options=[CLASS_REC, CLASS_NONREC], required=True),
        },
    )

with tab_fail:
    st.markdown("Fallos de los bloques del lazo. **Medición caída** → lazo abierto y alerta *No data*. "
                "**Ansible caído** → el controlador dispara pero no se libera espacio.")
    fail_df = st.data_editor(
        failures_to_df(sc.failures),
        num_rows="dynamic",
        width="stretch",
        key=k + "fail",
        column_config={"componente": st.column_config.SelectboxColumn(options=COMP_LABELS, required=True)},
    )

with tab_admin:
    st.markdown(
        "Acciones del administrador programadas a mano (además del administrador simulado). "
        "*Valor*: GB para liberar datos no recuperables, % para cambiar el umbral, minutos para silenciar."
    )
    admin_df = st.data_editor(
        pd.DataFrame(columns=["tiempo (min)", "acción", "valor"]).astype(
            {"tiempo (min)": float, "acción": str, "valor": float}
        ),
        num_rows="dynamic",
        width="stretch",
        key=k + "admin_tbl",
        column_config={"acción": st.column_config.SelectboxColumn(options=ACTION_LABELS, required=True)},
    )

with tab_diag:
    st.graphviz_chart(
        """
digraph G {
  rankdir=LR; node [shape=box, style="rounded,filled", fillcolor="#f4f4f2", fontname="Helvetica"];
  edge [fontname="Helvetica", fontsize=10];
  ref [label="θi = 80 %", shape=plaintext, fillcolor=none];
  cmp [label="Comparador\\ne = f − θi", shape=circle];
  ctl [label="Controlador\\nGrafana (on-off + 2 min)\\n+ Request Ansible (30 s)"];
  adm [label="Administrador\\n(lazo manual, 15-60 min)", fillcolor="#fde7ef"];
  prc [label="Proceso: Ansible\\ndocker system prune -f"];
  sum [label="Σ", shape=circle];
  dist [label="Perturbación d(t)", shape=plaintext, fillcolor=none];
  out [label="uso del disco (%)", shape=plaintext, fillcolor=none];
  med [label="Elemento de medición\\nnode-exporter → Prometheus (15 s)"];
  ref -> cmp [label="+"]; cmp -> ctl [label="e"]; ctl -> prc [label="u"];
  ctl -> adm [label="notificación"]; adm -> ctl [label="umbral / silencio / limpieza"];
  prc -> sum [label="− espacio liberado"]; dist -> sum [label="+"]; sum -> out;
  out -> med [constraint=false]; med -> cmp [label="f(kT) (−)"];
  prc -> ctl [label="nuevo uso", style=dashed];
}
"""
    )

# ----------------------------------------------------------------- simulación
try:
    params = Params(
        capacity_gb=float(capacity),
        threshold_pct=float(threshold),
        observation_pct=float(observation),
        critical_pct=float(critical),
        sample_period_s=int(sample),
        pending_s=int(pending),
        request_delay_s=int(req),
        exec_delay_min_s=int(ex_min),
        exec_delay_max_s=int(ex_max),
        repeat_interval_s=int(repeat_min) * 60,
        admin_delay_min_s=int(adm_min) * 60,
        admin_delay_max_s=int(adm_max) * 60,
        initial_pct=float(initial),
        initial_reclaimable_frac=float(rec_frac),
        prune_gb=float(prune_gb),
        failures_to_escalate=int(fails),
        duration_s=int(duration_min) * 60,
    )
    params.validate()
    cfg = SimConfig(
        params=params,
        disturbances=df_to_disturbances(dist_df),
        failures=df_to_failures(fail_df),
        admin_policy=AdminPolicy(admin_on, AdminActionType(admin_action), float(admin_value)),
        admin_actions=df_to_admin_actions(admin_df),
        seed=int(seed),
    )
except ValueError as exc:
    with tab_res:
        st.error(f"Parámetros no válidos: {exc}")
    st.stop()

if run_clicked or "result" not in st.session_state or st.session_state.get("scenario_run") != scen_key:
    with st.spinner("Simulando…"):
        st.session_state["result"] = simulate(cfg)
    st.session_state["cfg_run"] = cfg
    st.session_state["scenario_run"] = scen_key

res = st.session_state["result"]
cfg_run: SimConfig = st.session_state["cfg_run"]

with tab_res:
    if cfg_run != cfg:
        st.info("Has modificado la configuración. Pulsa **▶ Simular** para actualizar los resultados.")

    m = res.metrics
    cols = st.columns(7)
    cols[0].metric("Uso máximo", f"{m['max_usage_pct']:.1f} %")
    cols[1].metric("Tiempo > θi", fmt_duration(m["time_above_threshold_s"]))
    cols[2].metric("Prunes ejecutados", m["prunes"])
    cols[3].metric("Notificaciones al admin", m["escalations"])
    cols[4].metric("Tiempo muerto medio", fmt_duration(m["dead_time_mean_s"]),
                   help="Desde la primera muestra por encima de θi hasta la bajada del disco tras el prune.")
    cols[5].metric("Caídas del servicio", m["outages"])
    cols[6].metric("Tiempo caído", fmt_duration(m["time_in_outage_s"]))

    st.plotly_chart(build_figure(res, cfg_run.params), width="stretch")

    st.subheader("Registro de eventos")
    ev = res.events.copy()
    ev.insert(0, "hora", ev["t_s"].map(fmt_time))
    tipos = sorted(ev["tipo"].unique())
    default = [t for t in tipos if t != "info"]
    sel = st.multiselect("Filtrar por tipo", tipos, default=default)
    shown = ev[ev["tipo"].isin(sel)].drop(columns="t_s")
    st.dataframe(shown, width="stretch", hide_index=True, height=360)

    c1, c2 = st.columns(2)
    c1.download_button("Descargar eventos (CSV)", ev.to_csv(index=False).encode(), "eventos.csv", "text/csv")
    c2.download_button("Descargar series temporales (CSV)", res.timeseries.to_csv(index=False).encode(),
                       "series.csv", "text/csv")
