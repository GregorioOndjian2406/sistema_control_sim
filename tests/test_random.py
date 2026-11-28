"""Pruebas de los valores aleatorios (variabilidad de perturbaciones y prune)."""
from dataclasses import replace

import numpy as np
import pytest

from sim import AdminPolicy, Disturbance, DisturbanceProfile, DistKind, Params, SimConfig, simulate
from sim import engine as E


def _arrays(d: Disturbance, n=48 * 3600, seed=1):
    a = [np.zeros(n) for _ in range(3)]
    d.add_to(*a, 1, rng=np.random.default_rng(seed))
    return a


def test_step_sizes_and_gaps_within_bounds():
    d = Disturbance(DistKind.STEP, 30, 2.0, True, every_min=30, variability=0.3)
    rec = _arrays(d)[0]
    idx = np.flatnonzero(rec)
    sizes, gaps = rec[idx], np.diff(idx) / 60
    assert sizes.min() >= 1.4 - 1e-9 and sizes.max() <= 2.6 + 1e-9
    assert gaps.min() >= 21 - 1e-6 and gaps.max() <= 39 + 1e-6
    assert sizes.std() > 0.1 and gaps.std() > 1  # de verdad varía


def test_ramp_rate_fluctuates_per_segment():
    d = Disturbance(DistKind.RAMP, 0, 0.01, False, variability=0.5)
    nonrec = _arrays(d)[1] * 60  # GB/min
    assert nonrec.min() >= 0.005 - 1e-12 and nonrec.max() <= 0.015 + 1e-12
    seg = nonrec[: 15 * 60]
    assert np.allclose(seg, seg[0])          # constante dentro de cada tramo de 15 min
    assert len(np.unique(nonrec.round(12))) > 10


def test_zero_variability_is_exact():
    exact = simulate(SimConfig(Params(), DisturbanceProfile().to_disturbances(), seed=3))
    zero = simulate(SimConfig(Params(), DisturbanceProfile().to_disturbances(0.0), seed=3))
    assert exact.metrics == zero.metrics


def _cfg(seed, v=0.3, **prof):
    p = replace(Params(), prune_variability=v)
    return SimConfig(p, DisturbanceProfile(**prof).to_disturbances(v), admin_policy=AdminPolicy(enabled=False),
                     seed=seed)


def test_same_seed_reproducible_different_seed_differs():
    a, b, c = simulate(_cfg(5)), simulate(_cfg(5)), simulate(_cfg(6))
    assert a.metrics == b.metrics
    assert not a.timeseries["usage_pct"].equals(c.timeseries["usage_pct"])


def test_prune_efficiency_random_within_bounds():
    # Eficiencia 90 % ± 50 % → entre 45 % y 100 % (tope)
    r = simulate(_cfg(2, v=0.5, deploy_gb=3.0, deploy_every_min=20))
    eff = r.events.loc[r.events["tipo"] == E.EV_EXEC, "mensaje"].str.extract(r"\((\d+) % de lo recuperable")[0].astype(float)
    assert len(eff) >= 3
    assert eff.between(45, 100).all()
    assert eff.std() > 1


def test_streams_independent_between_disturbances():
    # Cambiar los logs no cambia los despliegues aleatorios
    a = SimConfig(Params(), DisturbanceProfile(logs_gb_per_min=0.005).to_disturbances(0.3), seed=4)
    b = SimConfig(Params(), DisturbanceProfile(logs_gb_per_min=0.02).to_disturbances(0.3), seed=4)
    from sim.engine import _Simulator

    assert np.array_equal(_Simulator(a).d_deploy, _Simulator(b).d_deploy)


def test_invalid_variability():
    with pytest.raises(ValueError):
        simulate(SimConfig(replace(Params(), prune_variability=1.5)))
