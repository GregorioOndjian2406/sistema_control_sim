"""Pruebas del motor de simulación frente al comportamiento esperado (AGENTS.md §9-10)."""
from dataclasses import replace

import pytest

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
    # Tiempo muerto de unos 3-4 min
    assert 120 <= r.metrics["dead_time_mean_s"] <= 5 * 60


def test_short_spike_no_actuation():
    r = run("spike")
    assert r.metrics["max_usage_pct"] > 80
    assert count(r, E.EV_FIRED) == 0
    assert r.metrics["prunes"] == 0


def test_burst_single_prune_no_outage():
    r = run("burst")
    assert r.metrics["prunes"] >= 1
    assert r.metrics["outages"] == 0
    assert r.metrics["max_usage_pct"] > 80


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
    p = replace(Params(), duration_s=1800, initial_pct=85, initial_reclaimable_frac=0.5, prune_efficiency=1.0)
    r = simulate(SimConfig(p, admin_policy=AdminPolicy(enabled=False)))
    end = r.timeseries.iloc[-1]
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
