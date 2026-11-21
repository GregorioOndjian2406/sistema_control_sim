"""Dashboard Streamlit: simulación del control de espacio en disco de una VM Docker.

Ejecutar con:  streamlit run app.py
"""
from __future__ import annotations

import streamlit as st

from charts import usage_figure
from sim import AdminPolicy, DisturbanceProfile, Params, SimConfig, simulate

st.set_page_config(page_title="Control de disco Docker", page_icon="💽", layout="wide")

SEED = 1  # semilla fija de los retardos aleatorios de Ansible
P, D = Params(), DisturbanceProfile()

# ----------------------------------------------------------------- barra lateral
st.sidebar.title("💽 Parámetros")

with st.sidebar.expander("Sistema", expanded=True):
    capacity = st.number_input("Capacidad del disco de la VM (GB)", 1.0, 10000.0, P.capacity_gb, 10.0)
    threshold = st.slider("Set point θi (%)", 10.0, 99.0, P.threshold_pct, 0.5,
                          help="Uso máximo permitido. Estacionario si el uso está a ±5 puntos de θi.")

with st.sidebar.expander("Controlador y Ansible", expanded=True):
    pending_min = st.number_input("Periodo pending de Grafana (min)", 0, 240, P.pending_s // 60, 1,
                                  help="e > 0 debe mantenerse este tiempo antes de disparar la alerta.")
    ignore_min = st.number_input("Tiempo que se ignora la alerta (min)", 0, 7 * 24 * 60,
                                 P.repeat_interval_s // 60, 15,
                                 help="Tras un prune automático no se lanza otro hasta que pase este tiempo.")
    prune_gb = st.number_input("GB que elimina docker prune", 0.0, 10000.0, P.prune_gb, 1.0,
                               help="Como máximo; solo puede borrar datos recuperables.")

with st.sidebar.expander("Perturbaciones (GB que entran)", expanded=True):
    st.caption("Cantidad 0 o periodo 0 = desactivada.")
    c1, c2 = st.columns(2)
    deploy_gb = c1.number_input("Despliegues (GB)", 0.0, 1000.0, D.deploy_gb, 0.5,
                                help="Imagen nueva en uso; la anterior pasa a recuperable.")
    deploy_every = c2.number_input("cada (min)", 0.0, 10080.0, D.deploy_every_min, 5.0, key="dep_every")
    logs = st.number_input("Logs sin rotación (GB/min, no recuperable)", 0.0, 100.0, D.logs_gb_per_min,
                           0.001, format="%.3f")
    c1, c2 = st.columns(2)
    build_gb = c1.number_input("Builds (GB, recuperable)", 0.0, 1000.0, D.build_gb, 0.5)
    build_every = c2.number_input("cada (min)", 0.0, 10080.0, D.build_every_min, 5.0, key="build_every")
    volume = st.number_input("Volúmenes/BD (GB/min, no recuperable)", 0.0, 100.0, D.volume_gb_per_min,
                             0.001, format="%.3f", help="Satura Ansible: el prune no puede borrarlo.")
    c1, c2 = st.columns(2)
    temp_gb = c1.number_input("Temporales (GB, no recup.)", 0.0, 1000.0, D.temp_gb, 0.5)
    temp_every = c2.number_input("cada (min)", 0.0, 10080.0, D.temp_every_min, 5.0, key="temp_every")

with st.sidebar.expander("Estado inicial", expanded=False):
    initial = st.slider("Uso inicial (%)", 0.0, 100.0, P.initial_pct, 0.5)
    rec_pct = st.slider("Parte recuperable del uso inicial (%)", 0, 100,
                        int(round(P.initial_reclaimable_frac * 100)), 5)

duration_h = st.sidebar.number_input("Duración simulada (h)", 1, 30 * 24, P.duration_s // 3600, 1)
run_clicked = st.sidebar.button("▶ Simular", type="primary", width="stretch")

# ----------------------------------------------------------------- configuración
try:
    params = Params(
        capacity_gb=float(capacity),
        threshold_pct=float(threshold),
        pending_s=int(pending_min) * 60,
        repeat_interval_s=int(ignore_min) * 60,
        prune_gb=float(prune_gb),
        initial_pct=float(initial),
        initial_reclaimable_frac=rec_pct / 100.0,
        duration_s=int(duration_h) * 3600,
    )
    params.validate()
except ValueError as exc:
    st.error(f"Parámetros no válidos: {exc}")
    st.stop()

profile = DisturbanceProfile(deploy_gb, deploy_every, logs, build_gb, build_every, volume, temp_gb, temp_every)
cfg = SimConfig(params, profile.to_disturbances(), admin_policy=AdminPolicy(enabled=False), seed=SEED)

if run_clicked or "result" not in st.session_state:
    with st.spinner("Simulando…"):
        st.session_state["result"] = simulate(cfg)
    st.session_state["cfg_run"] = cfg

# ----------------------------------------------------------------- resultados
st.title("Control de espacio en disco de una VM Docker")
st.caption("node-exporter → Prometheus → Grafana (on-off con periodo pending) → Request Ansible → "
           "`docker system prune -f`")

if st.session_state["cfg_run"] != cfg:
    st.info("Has cambiado parámetros. Pulsa **▶ Simular** para actualizar la gráfica.")

cfg_run: SimConfig = st.session_state["cfg_run"]
st.plotly_chart(usage_figure(st.session_state["result"], cfg_run.params), width="stretch")
st.caption("Zona gris: datos no recuperables (el prune no puede borrarlos). Zona azul clara: datos "
           "recuperables. Si el suelo gris sube con el tiempo, Ansible se acerca a la saturación.")
