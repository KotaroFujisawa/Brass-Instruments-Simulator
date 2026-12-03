"""反射フィルターを使い、B♭の発音で二重音が出る条件を探索する。"""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import partial
import hashlib
from itertools import product
import json
from pathlib import Path

from axisymmetric_cuda import TRUMPET_LIPS
from doublebuzz_metrics import diagnose_doublebuzz
import playability_lips as lips
from playability_shift_lips import LOWER_FREE, coupled_cup_shift
from render_trumpet_bach5c import MODEL as TRUMPET_MODEL, physical_note
from trombone_axisymmetric import LIPS as TROMBONE_LIPS, refined_trombone_mesh
from trumpet import ROOT, np


CASES = {
    "trumpet": dict(target_hz=466.1637615180899, trim_m=-0.023, note="Bb4", valves_semitones=[]),
    "trombone": dict(target_hz=233.08188075904496, trim_m=-0.067, note="Bb3", position=1.0),
}
FILTERS = {
    "trumpet": ROOT / "data/doublebuzz_trumpet_reflection.npz",
    "trombone": ROOT / "data/doublebuzz_trombone_reflection.npz",
}


def lip_parameters(instrument):
    case = CASES[instrument]
    if instrument == "trumpet":
        _, mesh = physical_note(dict(valves_semitones=(), tuning_m=case["trim_m"]))
        mechanics = TRUMPET_LIPS | TRUMPET_MODEL.get("lip_parameters", {})
    else:
        mesh = refined_trombone_mesh(case["position"], tuning=case["trim_m"])
        mechanics = TROMBONE_LIPS
    return mechanics | {"cup_area": float(np.pi * mesh["radius"][0]**2)}


def conditions(instrument, grid):
    target = CASES[instrument]["target_hz"]
    if grid == "asymmetric":
        min_pressure = 3.0 if instrument == "trumpet" else 2.5
        pressures = np.arange(min_pressure, 6.01, 0.5) * 1000
        ratios = np.arange(1.0, 1.161, 0.04)
        lower_ratios = (0.75, 0.85, 0.925, 1.075, 1.15, 1.25)
    elif grid == "extreme":
        pressures = np.r_[np.arange(2.5, 6.01, 0.5), 8., 10., 12.] * 1000
        ratios = (0.96, 1.0, 1.08, 1.16)
        lower_ratios = (0.45, 0.55, 0.65, 0.70, 1.50, 1.65, 1.80, 1.90)
    elif grid == "fine":
        if instrument == "trumpet":
            pressures = np.arange(3250.0, 4201.0, 50.0)
            ratios = np.arange(0.96, 1.031, 0.0025)
        else:
            pressures = np.arange(2750.0, 3551.0, 50.0)
            ratios = np.arange(0.98, 1.061, 0.0025)
        lower_ratios = (1.0,)
    elif grid == "wide":
        pressures = lips.PRESSURES
        ratios = lips.LIP_RATIOS[::2]
        lower_ratios = (1.0,)
    elif instrument == "trumpet":
        pressures = np.arange(3.25, 6.01, 0.25) * 1000
        ratios = np.arange(0.97, 1.141, 0.01)
        lower_ratios = (1.0,)
    else:
        pressures = np.arange(2.5, 6.01, 0.25) * 1000
        ratios = np.arange(0.97, 1.201, 0.01)
        lower_ratios = (1.0,)
    return [(float(p), float(f * target), float(lower))
            for p, f, lower in product(pressures, ratios, lower_ratios)]


def make_trace(fir, zc, fs, mechanics, condition):
    pressure, frequency, lower_ratio = condition
    constants = tuple(mechanics[key] for key in lips.LIP_KEYS)
    args = (
        fir, zc, lips.DURATION, fs, frequency, pressure, lips.REST, lips.ATTACK,
        lips.BOOST, lips.DECAY, *constants, mechanics.get("gap_frequency_ratio", 1.0),
        mechanics.get("gap_cubic_per_m2", 0.0),
    )
    if lower_ratio == 1.0:
        return lips.coupled_cup(*args)
    return coupled_cup_shift(*args, LOWER_FREE, 0.0, 0.0, 0.0, lower_ratio)[0]


def screen(fir, zc, fs, mechanics, target, condition):
    pressure, frequency, lower_ratio = condition
    wave = make_trace(fir, zc, fs, mechanics, condition)
    if len(wave) < round(lips.DURATION * fs):
        result = dict(classification="invalid", windows={})
    else:
        result = diagnose_doublebuzz(wave, None, fs, target, windows=lips.WINDOWS)
    return dict(blowing_pressure_pa=pressure, lip_frequency_hz=frequency,
                lower_frequency_ratio=lower_ratio, **result), wave


def save_candidates(output, instrument, grid, results, fs):
    by_condition = {
        (row["blowing_pressure_pa"], row["lip_frequency_hz"], row["lower_frequency_ratio"]): (row, wave)
        for row, wave in results
    }
    retain = set()
    for pressure, frequency, ratio in by_condition:
        row, _ = by_condition[pressure, frequency, ratio]
        if row["classification"] not in ("period_doubling", "two_tones", "transient"):
            continue
        include_onset = any(
            item["cup"]["classification"] in ("period_doubling", "two_tones")
            for item in row["windows"].values()
        )
        if not include_onset:
            continue
        retain.add((pressure, frequency, ratio))
        controls = [
            item for item in by_condition
            if item[1:] == (frequency, ratio) and by_condition[item][0]["classification"] == "ordinary_target"
        ]
        if controls:
            retain.add(min(controls, key=lambda item: abs(item[0] - pressure)))

    wave_dir = output / "reduced_waves"
    wave_dir.mkdir(exist_ok=True)
    for pressure, frequency, ratio in sorted(retain):
        row, wave = by_condition[pressure, frequency, ratio]
        name = f"{instrument}_{grid}_p{pressure:g}_f{frequency:.4f}_r{ratio:g}.npz"
        np.savez_compressed(wave_dir / name, cup_pa=wave, fs=fs)
        row["trace_file"] = f"reduced_waves/{name}"


def run(instrument, source, output, workers, grid):
    with np.load(source) as data:
        fir, zc, fs = data["fir"], float(data["zc"]), int(data["fs"])
    mechanics = lip_parameters(instrument)
    case = CASES[instrument] | dict(
        duration_s=lips.DURATION, rest_y_m=lips.REST, attack_s=lips.ATTACK,
        attack_boost=lips.BOOST, attack_decay_s=lips.DECAY, lip_parameters=mechanics,
        sample_rate_hz=fs, windows_s=lips.WINDOWS, grid=grid, filter_file=source.name,
        filter_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
        filter_taps=len(fir), characteristic_impedance=zc,
    )
    points = conditions(instrument, grid)
    evaluator = partial(screen, fir, zc, fs, mechanics, case["target_hz"])
    first = evaluator(points[0])
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = [first, *pool.map(evaluator, points[1:])]
    save_candidates(output, instrument, grid, results, fs)
    counts = Counter(row["classification"] for row, _ in results)
    path = output / f"{instrument}_{grid}_diagnostic.json"
    path.write_text(json.dumps(dict(metadata=case, counts=counts, trials=[row for row, _ in results]),
                               indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(instrument, grid, counts, path.name, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--instrument", choices=("trumpet", "trombone", "both"), default="both")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "output/doublebuzz_playability")
    parser.add_argument("--trumpet-filter", type=Path, default=FILTERS["trumpet"])
    parser.add_argument("--trombone-filter", type=Path, default=FILTERS["trombone"])
    parser.add_argument("--grid", choices=("symmetric", "asymmetric", "wide", "fine", "extreme"), action="append")
    parser.add_argument("--workers", type=int, default=5)
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("--workers must be positive.")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    selected = CASES if args.instrument == "both" else (args.instrument,)
    for grid in args.grid or ("symmetric",):
        for instrument in selected:
            run(instrument, getattr(args, instrument + "_filter"), args.output_dir, args.workers, grid)


if __name__ == "__main__":
    main()
