"""Pruebas del motor de simulación frente al comportamiento esperado (AGENTS.md §9-10)."""
from dataclasses import replace

import numpy as np

import pytest

from sim import (
    SCENARIOS,
    AdminAction,
    AdminActionType,
    AdminPolicy,
    Component,
    Disturbance,
    DisturbanceProfile,
    DistKind,
    Failure,
    Params,
    SimConfig,
    simulate,
)
from sim import engine as E


def run(key, seed=1, **overrides):
    s = SCENARIOS[key]
    p = replace(
        Params(),
        duration_s=int(s.duration_min * 60),
        initial_pct=s.initial_pct,
        initial_reclaimable_frac=s.initial_reclaimable_frac,
        **overrides,
    )
    return simulate(SimConfig(p, s.disturbances, s.failures, s.admin_policy, (), seed))


def count(res, kind):
    return int((res.events["tipo"] == kind).sum())


def test_normal_sawtooth_bounded():
    r = run("normal")
    assert r.metrics["prunes"] >= 2
    assert r.metrics["outages"] == 0
    assert r.metrics["max_usage_pct"] < 90
    # Tiempo muerto ≈ 31-35 min (dominado por el periodo pending de 30 min)
    assert 30 * 60 <= r.metrics["dead_time_mean_s"] <= 35 * 60


def test_short_spike_no_actuation():
    r = run("spike")
    assert r.metrics["max_usage_pct"] > 80
    assert count(r, E.EV_FIRED) == 0
    assert r.metrics["prunes"] == 0


def test_frequent_deploys_overshoot_then_blocked_prune():
    r = run("frequent")
    assert r.metrics["prunes"] >= 1
    assert count(r, E.EV_CRITICAL) >= 1
    # 1.er ciclo: sobreimpulso durante el tiempo muerto, sin caída
    first_exec = r.events[r.events["tipo"] == E.EV_EXEC]["t_s"].iloc[0]
    assert r.timeseries["usage_pct"].iloc[: int(first_exec)].max() < 100
    # 2.º ciclo: se vuelve a llenar antes de que acabe el tiempo ignorado → prune bloqueado → disco lleno
    assert count(r, E.EV_SUPPRESSED) >= 1
    assert r.metrics["outages"] >= 1


def test_saturation_escalates_without_chattering():
    r = run("saturation")
    assert r.metrics["escalations"] >= 1
    execs = r.events[r.events["tipo"] == E.EV_EXEC]
    reqs = r.events[(r.events["tipo"] == E.EV_REQUEST) & r.events["mensaje"].str.contains("automática")]
    gaps = reqs["t_s"].diff().dropna()
    assert (gaps >= Params().repeat_interval_s).all()
    assert len(execs) == len(reqs)


def test_fast_growth_reaches_critical_and_outage():
    r = run("fast")
    assert count(r, E.EV_CRITICAL) >= 1
    assert r.metrics["outages"] >= 1


def test_measurement_down_open_loop():
    r = run("meas_down")
    assert count(r, E.EV_NODATA) == 1
    ts = r.timeseries
    down = ts[ts["prom_up"] == 0]
    assert down["measured_pct"].isna().all()
    assert (down["u"] == 0).all()
    assert down["usage_pct"].max() > 95  # crece sin control


def test_ansible_down_fires_without_effect():
    r = run("ansible_down")
    assert count(r, E.EV_FIRED) >= 1
    assert count(r, E.EV_ANSIBLE_FAIL) >= 1
    assert r.metrics["prunes"] == 0
    assert r.metrics["escalations"] >= 1


def test_volume_clamped_to_capacity():
    p = replace(Params(), duration_s=600, initial_pct=90)
    d = (Disturbance(DistKind.STEP, 1, 50.0, False),)
    r = simulate(SimConfig(p, d, admin_policy=AdminPolicy(enabled=False)))
    total = r.timeseries["rec_gb"] + r.timeseries["nonrec_gb"]
    assert total.max() <= p.capacity_gb + 1e-9
    assert r.metrics["outages"] == 1


def test_prune_only_frees_reclaimable():
    # 42.5 GB recuperables y eficiencia 100 %: libera los 42.5, nada de lo no recuperable
    p = replace(Params(), duration_s=3600, initial_pct=85, initial_reclaimable_frac=0.5, prune_efficiency=1.0)
    r = simulate(SimConfig(p, admin_policy=AdminPolicy(enabled=False)))
    end = r.timeseries.iloc[-1]
    assert r.metrics["prunes"] == 1
    assert end["rec_gb"] == pytest.approx(0.0)
    assert end["nonrec_gb"] == pytest.approx(42.5)


def test_scheduled_admin_actions():
    p = replace(Params(), duration_s=1800, initial_pct=75)
    acts = (
        AdminAction(5, AdminActionType.SET_THRESHOLD, 70),
        AdminAction(10, AdminActionType.FREE_NONREC, 10),
    )
    r = simulate(SimConfig(p, admin_policy=AdminPolicy(enabled=False), admin_actions=acts))
    ts = r.timeseries
    assert ts.loc[ts["t_s"] == 5 * 60 + 1, "theta_pct"].item() == 70
    assert count(r, E.EV_ADMIN) == 2


def test_silence_blocks_actuation():
    p = replace(Params(), duration_s=3700, initial_pct=85)
    acts = (AdminAction(0, AdminActionType.SILENCE, 60),)
    r = simulate(SimConfig(p, admin_policy=AdminPolicy(enabled=False), admin_actions=acts))
    ts = r.timeseries
    assert (ts.loc[ts["t_s"] < 3600, "u"] == 0).all()
    # Al terminar el silencio, el controlador vuelve a actuar
    assert ts.loc[ts["t_s"] == 3600, "u"].item() == 1


def test_deterministic_with_seed():
    a, b = run("normal", seed=7), run("normal", seed=7)
    assert a.metrics == b.metrics


def test_invalid_params():
    with pytest.raises(ValueError):
        simulate(SimConfig(replace(Params(), exec_delay_min_s=200, exec_delay_max_s=10)))


# ------------------------------------------------------------------ nuevo AGENTS.md


def quiet(**kw):
    return SimConfig(replace(Params(), **kw), admin_policy=AdminPolicy(enabled=False))


def test_default_pending_is_30_min():
    assert Params().pending_s == 30 * 60
    r = simulate(quiet(duration_s=3 * 3600, initial_pct=85))
    fired = r.events[r.events["tipo"] == E.EV_FIRED]["t_s"]
    assert fired.iloc[0] == 30 * 60


def test_prune_frees_fraction_of_reclaimable():
    # 42.5 GB recuperables y eficiencia 40 %: libera 17 GB
    r = simulate(quiet(duration_s=3600, initial_pct=85, initial_reclaimable_frac=0.5, prune_efficiency=0.4))
    end = r.timeseries.iloc[-1]
    assert end["rec_gb"] == pytest.approx(25.5)
    assert end["usage_pct"] == pytest.approx(68.0)


def test_deployment_moves_previous_image_to_reclaimable():
    # Despliegues de 2 GB cada 10 min durante 30 min (3 despliegues)
    d = (Disturbance(DistKind.DEPLOY, 10, 2.0, False, end_min=31, every_min=10),)
    cfg = SimConfig(replace(Params(), duration_s=40 * 60, initial_pct=50, initial_reclaimable_frac=0.0),
                    d, admin_policy=AdminPolicy(enabled=False))
    end = simulate(cfg).timeseries.iloc[-1]
    # Cada despliegue suma 2 GB; la imagen en uso (2 GB) sigue siendo no recuperable
    assert end["rec_gb"] + end["nonrec_gb"] == pytest.approx(56.0)
    assert end["rec_gb"] == pytest.approx(6.0)
    assert end["nonrec_gb"] == pytest.approx(50.0)


def test_profile_builds_one_disturbance_per_active_type():
    prof = DisturbanceProfile(deploy_gb=2, deploy_every_min=30, logs_gb_per_min=0.01, build_gb=0,
                              volume_gb_per_min=0.02, temp_gb=1, temp_every_min=0)
    kinds = [(x.kind, x.reclaimable) for x in prof.to_disturbances()]
    assert kinds == [(DistKind.DEPLOY, False), (DistKind.RAMP, False), (DistKind.RAMP, False)]


def test_regime_steady_band():
    # Sin perturbaciones: 60 % está a 20 puntos de θi → transitorio; 77 % → estacionario
    r = simulate(quiet(duration_s=600, initial_pct=60))
    assert (r.timeseries["regime"] == E.Regime.TRANSIENT).all()
    r = simulate(quiet(duration_s=600, initial_pct=77))
    assert (r.timeseries["regime"] == E.Regime.STEADY).all()
    assert r.metrics["time_steady_s"] == pytest.approx(601)


def test_regime_follows_usage():
    r = run("normal")
    ts = r.timeseries
    steady = (ts["usage_pct"] - ts["theta_pct"]).abs() <= 5
    assert ((ts["regime"] == E.Regime.STEADY) == steady).all()
    assert count(r, E.EV_REGIME) >= 2


def test_escalates_after_two_failed_prunes():
    # Casi todo no recuperable: cada prune falla; 2.ª notificación tras el 2.º prune
    p = replace(Params(), duration_s=12 * 3600, initial_pct=83, initial_reclaimable_frac=0.02,
                repeat_interval_s=60 * 60)
    r = simulate(SimConfig(p, admin_policy=AdminPolicy(enabled=False)))
    execs = r.events[r.events["tipo"] == E.EV_EXEC]["t_s"]
    esc = r.events[r.events["tipo"] == E.EV_ESCALATION]["t_s"]
    assert len(execs) >= 2
    assert esc.min() == execs.iloc[1]


def test_admin_raises_set_point():
    p = replace(Params(), duration_s=6 * 3600, initial_pct=97, admin_delay_min_s=600, admin_delay_max_s=600)
    pol = AdminPolicy(True, AdminActionType.RAISE_THRESHOLD, 5.0)
    r = simulate(SimConfig(p, admin_policy=pol))
    # Uso ≥ 85 % (crítico): notificación inmediata; 10 min después el admin sube θi de 80 a 85
    assert r.timeseries.loc[r.timeseries["t_s"] == 601, "theta_pct"].item() == 85
    assert count(r, E.EV_ADMIN) >= 1


def test_prometheus_recovery_event():
    p = replace(Params(), duration_s=3 * 3600)
    r = simulate(SimConfig(p, failures=(Failure(Component.PROMETHEUS, 30, 90),),
                           admin_policy=AdminPolicy(enabled=False)))
    assert count(r, E.EV_NODATA) == 1 and count(r, E.EV_DATA_BACK) == 1


def test_prometheus_recovery_event_while_above_threshold():
    p = replace(Params(), duration_s=3 * 3600, initial_pct=85)
    r = simulate(SimConfig(p, failures=(Failure(Component.PROMETHEUS, 30, 90),),
                           admin_policy=AdminPolicy(enabled=False)))
    assert count(r, E.EV_DATA_BACK) == 1


def _base(v=0.0, **kw):
    from sim import AdminPolicy, DisturbanceProfile, Params, SimConfig
    p = Params(prune_variability=v, **kw)
    return SimConfig(p, DisturbanceProfile().to_disturbances(v), admin_policy=AdminPolicy(enabled=False), seed=3)


def test_identical_change_does_not_alter_run():
    from dataclasses import replace

    from sim import ConfigChange, DisturbanceProfile, simulate
    prof = DisturbanceProfile(deploy_gb=0.0, logs_gb_per_min=0.02)  # solo rampas: no hay periodo que reiniciar
    base = replace(_base(), disturbances=prof.to_disturbances())
    t = 10 * 3600
    same = replace(base, disturbances=prof.to_disturbances(0.0, origin_min=t / 60))
    a = simulate(base).timeseries
    b = simulate(replace(base, changes=(ConfigChange(t, same, "igual"),))).timeseries
    assert np.allclose(a["usage_pct"], b["usage_pct"])


def test_steps_restart_period_at_change():
    from dataclasses import replace

    from sim import ConfigChange, DisturbanceProfile, simulate
    base = _base()
    t = 10 * 3600 + 7 * 60
    prof = DisturbanceProfile(deploy_gb=2.0, deploy_every_min=30.0, logs_gb_per_min=0.0)
    b = simulate(replace(base, changes=(ConfigChange(t, replace(base, disturbances=prof.to_disturbances(
        origin_min=t / 60)), ""),))).timeseries
    steps = b.loc[(b["t_s"] >= t) & (b["disturbance_gb"] > 0), "t_s"]
    assert steps.iloc[0] == t + 30 * 60


def test_change_keeps_past_and_switches_params():
    from dataclasses import replace

    from sim import ConfigChange, DisturbanceProfile, Params, simulate
    from sim.engine import EV_CHANGE
    base = _base(0.3)
    t = 6 * 3600
    new = replace(base, params=Params(threshold_pct=70.0, prune_variability=0.3, duration_s=60 * 3600),
                  disturbances=DisturbanceProfile(volume_gb_per_min=0.05).to_disturbances(0.3, origin_min=t / 60))
    a = simulate(base)
    b = simulate(replace(base, changes=(ConfigChange(t, new, "cambio"),)))
    i = t // base.params.dt_s
    assert (a.timeseries["usage_pct"].iloc[:i] == b.timeseries["usage_pct"].iloc[:i]).all()
    assert len(b.timeseries) == 60 * 3600 + 1
    assert b.timeseries["theta_pct"].iloc[i] == 70.0
    assert ((b.events["tipo"] == EV_CHANGE) & (b.events["t_s"] == t)).sum() == 1
    # Primer escalón del nuevo tramo en t + periodo (sin despliegues: solo rampas desde t)
    assert b.timeseries["disturbance_gb"].iloc[i:].min() > 0


def test_temp_files_deleted_after_lifetime():
    prof = DisturbanceProfile(deploy_gb=0.0, logs_gb_per_min=0.0, temp_gb=3.0, temp_every_min=100.0,
                              temp_life_min=2.0)
    p = replace(Params(), duration_s=4 * 3600, initial_pct=50)
    ts = simulate(SimConfig(p, prof.to_disturbances(), admin_policy=AdminPolicy(enabled=False))).timeseries
    assert ts["nonrec_gb"].iloc[100 * 60 + 30] == pytest.approx(ts["nonrec_gb"].iloc[0] + 3.0)
    assert ts["nonrec_gb"].iloc[102 * 60 + 30] == pytest.approx(ts["nonrec_gb"].iloc[0])  # borrados
    # Sin vida (0 = nunca) se quedan
    ts0 = simulate(SimConfig(p, replace(prof, temp_life_min=0.0).to_disturbances(),
                             admin_policy=AdminPolicy(enabled=False))).timeseries
    assert ts0["nonrec_gb"].iloc[-1] == pytest.approx(ts0["nonrec_gb"].iloc[0] + 6.0)


def test_admin_checks_disk_before_acting():
    # Crítico → aviso al admin; el prune llega antes y el admin, al revisar (< θi − 5), no actúa.
    r = run("frequent")
    skips = r.events[r.events["tipo"] == E.EV_ADMIN_SKIP]
    assert len(skips) >= 1
    for t in skips["t_s"]:
        assert r.timeseries["usage_pct"].iloc[int(t)] < 75
    acts = r.events[r.events["tipo"] == E.EV_ADMIN]["t_s"]
    for t in acts:
        assert r.timeseries["usage_pct"].iloc[int(t) - 1] >= 75  # solo actúa si hace falta
