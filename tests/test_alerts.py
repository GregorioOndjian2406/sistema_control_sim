"""Pruebas de contadores, notificaciones y marcadores."""
from alerts import counts, markers, recent, toasts_between
from sim import AdminPolicy, DisturbanceProfile, Params, SimConfig, simulate
from sim import engine as E


def _run(**prof):
    cfg = SimConfig(Params(), DisturbanceProfile(**prof).to_disturbances(), admin_policy=AdminPolicy(enabled=False))
    return simulate(cfg)


def test_counts_live_and_total():
    r = _run()
    c_end = counts(r.events, 1e12)
    assert c_end["Prunes ejecutados"][0] == c_end["Prunes ejecutados"][1] == r.metrics["prunes"]
    assert c_end["Alertas disparadas"][1] >= r.metrics["fires"]
    first_exec = r.events.loc[r.events["tipo"] == E.EV_EXEC, "t_s"].iloc[0]
    assert counts(r.events, first_exec - 1)["Prunes ejecutados"][0] == 0
    assert counts(r.events, first_exec)["Prunes ejecutados"][0] == 1


def test_ignored_alerts_counted_when_growth_is_fast():
    # 5 GB cada 10 min: tras el prune se vuelve a superar θi antes de 240 min
    r = _run(deploy_gb=5.0, deploy_every_min=10)
    assert counts(r.events, 1e12)["Alertas ignoradas"][1] >= 1


def test_toasts_and_recent_window():
    r = _run()
    t = r.events.loc[r.events["tipo"] == E.EV_FIRED, "t_s"].iloc[0]
    assert E.EV_FIRED in set(toasts_between(r.events, t - 1, t)["tipo"])
    assert toasts_between(r.events, t, t).empty
    rec = recent(r.events, t, n=3)
    assert len(rec) <= 3 and rec["t_s"].max() <= t and rec.iloc[0]["t_s"] == rec["t_s"].max()
    assert "info" not in set(recent(r.events, 1e12, n=1000)["tipo"])


def test_markers_on_usage_line():
    r = _run()
    m = markers(r.events, r.timeseries, 1)
    assert set(m["tipo"]) >= {E.EV_FIRED, E.EV_EXEC}
    assert m["y"].between(0, 100).all()
