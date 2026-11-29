"""Ejecuta una simulación desde la línea de comandos y muestra métricas y eventos.

Ejemplo:  python -m sim --horas 48 --despliegue-gb 2 --despliegue-cada 30 --eficiencia 90
"""
from __future__ import annotations

import argparse

from .engine import EV_INFO, SimConfig, simulate
from .models import AdminPolicy, DisturbanceProfile
from .params import STEADY_BAND_PCT, Params


def _fmt(t_s: float | None) -> str:
    if t_s is None:
        return "—"
    t = int(round(t_s))
    return f"{t // 3600:02d}:{(t % 3600) // 60:02d}:{t % 60:02d}"


def main() -> None:
    d, p = DisturbanceProfile(), Params()
    ap = argparse.ArgumentParser(prog="python -m sim", description=__doc__.splitlines()[0])
    a = ap.add_argument
    a("--horas", type=float, default=p.duration_s / 3600, help="duración simulada (h)")
    a("--capacidad", type=float, default=p.capacity_gb, help="capacidad del disco (GB)")
    a("--umbral", type=float, default=p.threshold_pct, help="set point θi (%%)")
    a("--uso-inicial", type=float, default=p.initial_pct, help="uso inicial (%%)")
    a("--frac-rec", type=float, default=p.initial_reclaimable_frac, help="fracción recuperable inicial (0-1)")
    a("--eficiencia", type=float, default=p.prune_efficiency * 100, help="%% de lo recuperable que libera cada prune")
    a("--ignorar-min", type=float, default=p.repeat_interval_s / 60, help="min que se ignora la alerta entre prunes")
    a("--pending-min", type=float, default=p.pending_s / 60, help="periodo pending de Grafana (min)")
    a("--despliegue-gb", type=float, default=d.deploy_gb)
    a("--despliegue-cada", type=float, default=d.deploy_every_min, help="min")
    a("--logs", type=float, default=d.logs_gb_per_min, help="GB/min")
    a("--build-gb", type=float, default=d.build_gb)
    a("--build-cada", type=float, default=d.build_every_min, help="min")
    a("--volumen", type=float, default=d.volume_gb_per_min, help="GB/min")
    a("--temp-gb", type=float, default=d.temp_gb)
    a("--temp-cada", type=float, default=d.temp_every_min, help="min")
    a("--temp-vida", type=float, default=d.temp_life_min, help="min hasta que se borra cada temporal (0 = nunca)")
    a("--variabilidad", type=float, default=0.0, help="aleatoriedad ±%% de perturbaciones y prune (0 = exacto)")
    a("--semilla", type=int, default=1)
    a("--eventos", type=int, default=40, help="nº máximo de eventos a mostrar (0 = ninguno)")
    args = ap.parse_args()

    params = Params(
        capacity_gb=args.capacidad,
        threshold_pct=args.umbral,
        initial_pct=args.uso_inicial,
        initial_reclaimable_frac=args.frac_rec,
        prune_efficiency=args.eficiencia / 100.0,
        prune_variability=args.variabilidad / 100.0,
        repeat_interval_s=int(round(args.ignorar_min * 60)),
        pending_s=int(round(args.pending_min * 60)),
        duration_s=int(round(args.horas * 3600)),
    )
    prof = DisturbanceProfile(
        args.despliegue_gb, args.despliegue_cada, args.logs, args.build_gb, args.build_cada,
        args.volumen, args.temp_gb, args.temp_cada, args.temp_vida,
    )
    res = simulate(SimConfig(params, prof.to_disturbances(args.variabilidad / 100.0), admin_policy=AdminPolicy(enabled=False),
                             seed=args.semilla))
    m = res.metrics
    print(f"Uso máximo ............... {m['max_usage_pct']:.1f} %")
    print(f"Uso final ................ {res.timeseries['usage_pct'].iloc[-1]:.1f} %")
    print(f"Alertas disparadas ....... {m['fires']}")
    print(f"Prunes ejecutados ........ {m['prunes']}")
    print(f"Notificaciones al admin .. {m['escalations']}")
    print(f"Tiempo muerto medio ...... {_fmt(m['dead_time_mean_s'])}")
    print(f"Tiempo > θi .............. {_fmt(m['time_above_threshold_s'])}")
    print(f"Tiempo estacionario ...... {_fmt(m['time_steady_s'])}  (|uso − θi| <= {STEADY_BAND_PCT:.0f})")
    print(f"Tiempo transitorio ....... {_fmt(m['time_transient_s'])}")
    print(f"Caídas del servicio ...... {m['outages']}")
    if args.eventos:
        ev = res.events[res.events["tipo"] != EV_INFO].head(args.eventos)
        print("\nEventos:")
        for _, r in ev.iterrows():
            print(f"  {_fmt(r['t_s'])}  [{r['tipo']}] {r['mensaje']}")


if __name__ == "__main__":
    main()
