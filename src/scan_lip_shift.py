"""Sweep lower-lip constraints for the BB-flat tuba pedal B-flat."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

from axisymmetric_cuda import Device
from playability_bore import weak_pulse_response
from playability_lips import DURATION, LIP_KEYS, coupled_cup, evaluate
from playability_shift_lips import LOWER_FIXED, LOWER_FREE, LOWER_RIM, coupled_cup_shift
from render_tuba_scale import LIPS, PRESET, build_load, refined_tuba_mesh, settings
from trumpet import ROOT, np


MODES = {'free': LOWER_FREE, 'rim': LOWER_RIM, 'fixed': LOWER_FIXED}
RIM = (8., 2., .0002)
DIAGNOSTICS = ('upper_open_rms_m', 'lower_open_rms_m', 'lower_axial_rms_m',
               'rim_contact_fraction', 'mean_gap_m')
DEFAULT_PRESSURES = (.75, 1.5, 2.5, 3.3, 4.5, 6, 8, 9, 10, 12, 14, 16, 18, 20)


def reflection_for_pedal(note, mesh, path):
    expected = dict(note=note['note'], trim_m=note['trim_m'], valves=list(note['valves']),
                    lip_reference_hz=note['lip_frequency_hz'], tube_cells=len(mesh['cells']))
    if path.is_file():
        with np.load(path) as archive:
            if json.loads(str(archive['metadata'])) != expected:
                raise ValueError(f'Reflection filter belongs to another mesh: {path}')
            return {key: archive[key] for key in ('fir', 'fs', 'zc', 'peaks')}

    data = weak_pulse_response(Device(), mesh, build_load(mesh), 18.)
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix('.pending.npz')
    np.savez(partial, **data, metadata=json.dumps(expected))
    partial.replace(path)
    return data


def run_scan(output, workers, pressures):
    note = next(row for row in settings(PRESET) if row['note'] == 'Bb1')
    mesh = refined_tuba_mesh(tuple(note['valves']), tuning=note['trim_m'],
                             axial_scale=note.get('axial_scale', 1.),
                             dr=note.get('radial_spacing_m', .0075))
    response = reflection_for_pedal(note, mesh, output / 'Bb1_matched_reflection.npz')
    fir, fs, zc = response['fir'], int(response['fs']), float(response['zc'])
    mechanics = LIPS | note['lip_parameters'] | {'cup_area': float(np.pi * mesh['radius'][0]**2)}
    lip_constants = tuple(mechanics[key] for key in LIP_KEYS) + (
        mechanics.get('gap_frequency_ratio', 1.), mechanics.get('gap_cubic_per_m2', 0.))
    controls = tuple(note[key] for key in ('rest_y_m', 'attack_s', 'attack_boost', 'attack_decay_s'))

    reference = (fir, zc, DURATION, fs, note['lip_frequency_hz'], note['blowing_pressure_pa'],
                 *controls, *lip_constants)
    old_pressure = coupled_cup(*reference)
    independent, diagnostics = coupled_cup_shift(*reference, LOWER_FREE, *RIM)
    np.testing.assert_allclose(independent, old_pressure, rtol=1e-7, atol=1e-6)
    if abs(diagnostics[0] - diagnostics[1]) > 1e-10:
        raise AssertionError('Equal free lip parameters must reproduce symmetric motion.')
    symmetry_error = float(np.max(abs(independent - old_pressure)))
    print(f'Symmetric baseline error: {symmetry_error:.3g} Pa', flush=True)

    lip_values = sorted({*np.arange(44., 78.01, 2.).tolist(), note['lip_frequency_hz']})
    conditions = [(mode, frequency, 1000 * pressure)
                  for mode in MODES for pressure in pressures for frequency in lip_values]

    def trial(condition):
        mode, frequency, pressure = condition
        wave, diagnostics = coupled_cup_shift(fir, zc, DURATION, fs, frequency, pressure, *controls,
                                               *lip_constants, MODES[mode], *RIM)
        outcome = evaluate(note['note'], note['target_hz'], frequency, pressure, wave, fs,
                           response['peaks'], 18.)
        for key, value in zip(DIAGNOSTICS, diagnostics):
            outcome[key] = float(value) if np.isfinite(value) else None
        if mode != 'rim':
            outcome['rim_contact_fraction'] = None
        return dict(mode=mode, **outcome)

    rows = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for index, result in enumerate(pool.map(trial, conditions), 1):
            rows.append(result)
            if index % (len(lip_values) * len(pressures)) == 0:
                mode = result['mode']
                mode_rows = [row for row in rows if row['mode'] == mode]
                print(mode, dict(Counter(row['outcome'] for row in mode_rows)), flush=True)
    payload = dict(note=note, duration_s=DURATION, sample_rate_hz=fs, rows=rows,
                   rim=dict(zip(('stiffness_ratio', 'damping_ratio', 'preload_m'), RIM)),
                   symmetric_cup_max_abs_pa=symmetry_error,
                   lips_hz=lip_values, pressures_kpa=list(pressures),
                   near_dc_max_reflection=float(np.max(abs(np.fft.rfft(fir, 16384))[:9])))
    partial = output / 'reduced_trials.pending.json'
    partial.write_text(json.dumps(payload, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    partial.replace(output / 'reduced_trials.json')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'output' / 'lip_shift_study')
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--pressures-kpa', type=float, nargs='+', default=DEFAULT_PRESSURES)
    args = parser.parse_args()
    if args.workers < 1 or any(not np.isfinite(p) or p <= 0 for p in args.pressures_kpa):
        parser.error('Workers and blowing pressures must be positive.')
    args.output_dir.mkdir(parents=True, exist_ok=True)
    run_scan(args.output_dir, args.workers, sorted(set(args.pressures_kpa)))


if __name__ == '__main__':
    main()
