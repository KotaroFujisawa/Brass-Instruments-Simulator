"""Test candidate double-buzz conditions with the full nonlinear brass model."""
import argparse
from functools import cache
import json
from pathlib import Path
import time

from axisymmetric_cuda import Device, Run, TRUMPET_LIPS
import playability_lips as sweep
from render_trumpet_bach5c import MODEL as TRUMPET_MODEL, physical_note
from render_trumpet_bell import build_load
from trombone_axisymmetric import LIPS as TROMBONE_LIPS, refined_trombone_mesh
from trumpet import ROOT, np


DURATION = .62
TRACE_FS = 96000
MODES = ('trumpet', 'trombone')
TARGETS = {'trumpet': 440 * 2**(1/12), 'trombone': 220 * 2**(1/12)}
TRIMS = {'trumpet': -.023, 'trombone': -.067}
PROBES = {
    'trumpet': (
        (475.48704, 4., 1.), (484.81031, 4., 1.), (494.13359, 4.5, 1.),
        (503.45686, 5., 1.), (475.48704, 6., 1.),
        (456.84049, 3.25, 1.), (456.84049, 3.4, 1.), (456.84049, 3.5, 1.),
        (456.84049, 3.6, 1.), (456.84049, 3.75, 1.), (461.50212, 3.75, 1.),
        (456.84049, 3.5, .925),
    ),
    'trombone': (
        (242.40516, 3., 1.), (265.71334, 5., 1.), (242.40516, 4.5, 1.),
        (265.71334, 6., 1.),
        (237.74352, 2.5, 1.), (237.74352, 2.75, 1.), (237.74352, 3., 1.),
        (237.74352, 3.5, 1.), (263.38253, 4.5, 1.), (261.05171, 4.5, 1.),
        (237.74352, 3., .925), (270.37498, 4., .925),
        (246.48409, 3.1, 1.), (223.75861, 4.5, 1.65),
    ),
}


def save_json(path, data):
    temp = path.with_suffix('.pending')
    temp.write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + '\n',
                    encoding='utf-8', newline='\n')
    temp.replace(path)


@cache
def geometry(instrument):
    if instrument == 'trumpet':
        _, mesh = physical_note(dict(valves_semitones=(), tuning_m=TRIMS[instrument]))
        config = TRUMPET_MODEL.copy()
        lips = TRUMPET_LIPS | config.pop('lip_parameters', {})
    else:
        mesh = refined_trombone_mesh(1, tuning=TRIMS[instrument])
        config = dict(thermoviscous=True, radiation_order=2, reservoir_inflow=True)
        lips = TROMBONE_LIPS
    lips = lips | {'cup_area': float(np.pi * mesh['radius'][0]**2)}
    return mesh, build_load(mesh), config | {'lip_parameters': lips}


def probe_id(instrument, frequency, pressure, ratio):
    return f'{instrument}_{pressure:g}kPa_{frequency:.5f}Hz_r{ratio:g}'


def solve(device, instrument, frequency, pressure, ratio, duration):
    mesh, load, config = geometry(instrument)
    began = time.perf_counter()
    meta = dict(id=probe_id(instrument, frequency, pressure, ratio), instrument=instrument,
                target_hz=TARGETS[instrument], lip_frequency_hz=frequency,
                blowing_pressure_kpa=pressure, lower_frequency_ratio=ratio, duration_s=duration)
    options = None if ratio == 1. else {'mode': 'free', 'frequency_ratio': ratio}
    errors = []
    for guard, cfl in ((1.9, .73), (2.6, .55)):
        try:
            with Run(device, mesh, duration, lip_hz=frequency, pressure=pressure * 1000.,
                     rest_y=sweep.REST, attack=sweep.ATTACK, attack_boost=sweep.BOOST,
                     attack_decay=sweep.DECAY, guard=guard, cfl=cfl, hold=duration,
                     trace_fs=TRACE_FS, exterior_load=load, record_bell=True,
                     lower_lip=options, **config) as run:
                run.until()
                trace, bell = run.history(), run.bell_history()
                dt = run.dt
                fallback_count = run.fallbacks
            modal = bell @ (load.basis * load.weights[:, None])
            radio = load.radiate(modal, TRACE_FS, angles_deg=(0.,), distance_m=1.)[:, 0]
            if not np.isfinite(trace).all() or not np.isfinite(radio).all():
                raise RuntimeError('Nonfinite pressure or lip trace.')
            elapsed = time.perf_counter() - began
            meta.update(time_step_s=dt, fallbacks=int(fallback_count), compute_wall_s=elapsed,
                        waveform=f"{meta['id']}.npz", solver_retries=errors)
            return meta, trace, radio
        except RuntimeError as error:
            errors.append(str(error))
    return meta | {'classification': 'invalid', 'solver_retries': errors}, None, None


def run_probes(output, cases, duration):
    output.mkdir(parents=True, exist_ok=True)
    (output / 'waves').mkdir(exist_ok=True)
    raw_path = output / 'nonlinear_raw.json'
    if raw_path.is_file():
        report = json.loads(raw_path.read_bytes())
        if report['duration_s'] != duration:
            raise ValueError('Use another output folder for a different waveform duration.')
    else:
        report = dict(duration_s=duration, sample_rate_hz=TRACE_FS, pipe_trim_m=TRIMS,
                      receiver_distance_m=1., attack_s=sweep.ATTACK, attack_boost=sweep.BOOST,
                      attack_decay_s=sweep.DECAY, lip_rest_y_m=sweep.REST, trials=[])
    done = {row['id'] for row in report['trials']}
    pending = {probe_id(*case): case for case in cases if probe_id(*case) not in done}
    if not pending:
        return
    device = Device()
    report['device'] = device.name
    for case in pending.values():
        result, trace, wave = solve(device, *case, duration)
        if trace is not None:
            np.savez_compressed(output / 'waves' / result['waveform'], cup_pa=trace[:, 0],
                                radiated_pa=wave, upper_y_m=trace[:, 3],
                                lower_y_m=trace[:, 12] if trace.shape[1] > 12 else trace[:, 3],
                                fs=TRACE_FS)
        report['trials'].append(result)
        save_json(raw_path, report)
        print(result['id'], 'saved' if trace is not None else 'invalid',
              round(result.get('compute_wall_s', 0.), 2), flush=True)


def assess(output):
    from doublebuzz_metrics import diagnose_doublebuzz

    report = json.loads((output / 'nonlinear_raw.json').read_bytes())
    for row in report['trials']:
        if not row.get('waveform'):
            continue
        with np.load(output / 'waves' / row['waveform']) as fields:
            row['diagnosis'] = diagnose_doublebuzz(fields['cup_pa'], fields['radiated_pa'],
                                                   int(fields['fs']), row['target_hz'])
        print(row['id'], row['diagnosis']['classification'], flush=True)
    save_json(output / 'nonlinear_results.json', report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'output/doublebuzz_playability')
    parser.add_argument('--candidate', nargs=4, action='append', default=[],
                        metavar=('INSTRUMENT', 'UPPER_HZ', 'PRESSURE_KPA', 'LOWER_RATIO'))
    parser.add_argument('--duration', type=float, default=DURATION)
    parser.add_argument('--assess', action='store_true')
    args = parser.parse_args()
    if args.assess:
        assess(args.output_dir)
        return
    cases = []
    for instrument, *coordinates in args.candidate:
        values = tuple(float(item) for item in coordinates)
        if instrument not in MODES or not all(np.isfinite(x) and x > 0. for x in values):
            parser.error('Candidates require a supported instrument and three positive finite settings.')
        cases.append((instrument, *values))
    if not cases:
        cases = [(name, *probe) for name, probes in PROBES.items() for probe in probes]
    if not np.isfinite(args.duration) or args.duration < .3:
        parser.error('Duration must be at least 0.3 s.')
    run_probes(args.output_dir, cases, args.duration)


if __name__ == '__main__':
    main()
