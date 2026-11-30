"""Compare lower-lip boundary conditions on the BB-flat tuba pedal B-flat."""
import argparse
import json
import math
import time
from pathlib import Path

from axisymmetric_cuda import Device, LOWER_LIP_DEFAULTS, Run, pack_lower_lip
from compare_trumpet_bell import harmonic_rms
from render_trumpet_bell import build_load
from render_tuba_scale import LIPS, MODEL, PRESET, TRACE_FS, settings
from tuba_axisymmetric import refined_tuba_mesh
from trumpet import C, RHO, ROOT, measure, np, signal


RECEIVER_M = 1.
REFERENCE_PA = 20e-6
SUSTAINED_WINDOW_S = .12
RADIATION_END_BUFFER_S = .01
PERIODICITY_MIN = .90
CUP_RMS_MIN_PA = 40.
MAX_WINDOW_CHANGE_CENTS = 30.
TARGET_TOLERANCE_CENTS = 75.
MODES = ('free', 'rim', 'fixed')


def periodicity_diagnostics(samples, fs, target):
    """Check the measured period without the original overlap-count normalization."""
    samples = np.asarray(samples, dtype=np.float64)
    centered = samples - np.mean(samples)
    n = len(centered)
    low_lag = math.ceil(fs / 1100.)
    high_lag = min(math.floor(fs / 18.), n - 2)
    lags = np.arange(low_lag, high_lag + 1)
    prefix = np.r_[0., np.cumsum(centered**2)]
    if len(lags) < 3 or prefix[-1] <= 1e-9:
        return dict(frequency_hz=None, correlation=None, target_lag_correlations={})
    numerator = signal.fftconvolve(centered, centered[::-1], mode='full')[n - 1 + lags]
    denominator = np.sqrt(prefix[n - lags] * (prefix[n] - prefix[lags]))
    correlation = np.divide(numerator, denominator, out=np.zeros_like(numerator), where=denominator > 0.)
    peaks, _ = signal.find_peaks(correlation)
    frequency = score = None
    if len(peaks):
        least = .99 * np.max(correlation[peaks])
        candidates = peaks[correlation[peaks] >= least]
        if len(candidates):
            best = candidates[0]
            left, center, right = correlation[best - 1:best + 2]
            curvature = left - 2 * center + right
            delta = .5 * (left - right) / curvature if curvature else 0.
            frequency = float(fs / (lags[best] + delta))
            score = float(center)
    target_lag = fs / target
    ratio = 2**(TARGET_TOLERANCE_CENTS / 1200)
    alternatives = {}
    for factor, label in ((.5, 'T/2'), (1., 'T'), (2., '2T'), (3., '3T')):
        band = (lags >= factor * target_lag / ratio) & (lags <= factor * target_lag * ratio)
        alternatives[label] = float(np.max(correlation[band])) if band.any() else None
    return dict(frequency_hz=frequency, correlation=score, target_lag_correlations=alternatives)


def inspect_trial(note, mode, pressure, duration, trace, wave, cup_area):
    end = duration - RADIATION_END_BUFFER_S
    middle = end - SUSTAINED_WINDOW_S
    start = middle - SUSTAINED_WINDOW_S
    early = measure(trace, fs=TRACE_FS, start=start, end=middle, min_hz=18., max_hz=1100.)
    late = measure(trace, fs=TRACE_FS, start=middle, end=end, min_hz=18., max_hz=1100.)
    selection = slice(round(middle * TRACE_FS), round(end * TRACE_FS))
    steady = trace[selection].astype(np.float64)
    radiated_wave = wave[selection].astype(np.float64)
    radiated_rms = float(np.std(radiated_wave))
    # Acoustic pressure at the bell receiver is used at its physical amplitude.
    spl = 20 * math.log10(radiated_rms / REFERENCE_PA) if radiated_rms > 0 else None
    target = note['target_hz']
    frequency = late['frequency']
    cents = 1200 * math.log2(frequency / target) if frequency > 0 else None
    frequency_change = (
        1200 * math.log2(frequency / early['frequency'])
        if frequency > 0 and early['frequency'] > 0 else None
    )
    if late['rms'] < CUP_RMS_MIN_PA or early['rms'] < CUP_RMS_MIN_PA and late['rms'] <= 2 * CUP_RMS_MIN_PA:
        outcome = 'no_sustain'
    elif (frequency_change is None or abs(frequency_change) > MAX_WINDOW_CHANGE_CENTS
          or min(early['periodicity'], late['periodicity']) < PERIODICITY_MIN
          or late['rms'] < .65 * early['rms']):
        outcome = 'unstable'
    else:
        outcome = 'target' if abs(cents) <= TARGET_TOLERANCE_CENTS else 'other'
    harmonics = []
    if outcome in ('target', 'other'):
        harmonics = harmonic_rms(radiated_wave, TRACE_FS, frequency, 8)

    upper = steady[:, 2:4]
    lower = steady[:, 11:13] if mode != 'legacy' else upper
    gap = upper[:, 1] + lower[:, 1]
    rim_force = steady[:, 13] if mode != 'legacy' else np.zeros(len(steady))
    upper_rms = np.std(upper, axis=0)
    lower_rms = np.std(lower, axis=0)
    swept_parts = steady[:, 14:16] if mode != 'legacy' else np.repeat(steady[:, 5:6] / 2, 2, axis=1)
    measured_wave = np.column_stack((wave, np.zeros((len(wave), 3))))
    radiation_period = measure(measured_wave, fs=TRACE_FS, start=middle, end=end,
                               min_hz=18., max_hz=1100.)
    acoustic_residual = steady[:, 0] - steady[:, 8] - RHO * C / cup_area * steady[:, 1]
    previous = slice(round(start * TRACE_FS), round(middle * TRACE_FS))
    period_check = {
        'cup_early': periodicity_diagnostics(trace[previous, 0], TRACE_FS, target),
        'cup_late': periodicity_diagnostics(steady[:, 0], TRACE_FS, target),
        'radiation_early': periodicity_diagnostics(wave[previous], TRACE_FS, target),
        'radiation_late': periodicity_diagnostics(radiated_wave, TRACE_FS, target),
    }
    return dict(
        note=note['note'], lower_lip_mode=mode, blowing_pressure_pa=pressure, target_hz=target,
        outcome=outcome, cup_frequency_hz=frequency or None,
        radiated_frequency_hz=radiation_period['frequency'] or None, pitch_error_cents=cents,
        cup_early_frequency_hz=early['frequency'] or None, cup_periodicity=late['periodicity'],
        radiated_periodicity=radiation_period['periodicity'],
        frequency_change_cents=frequency_change, cup_rms_pa=late['rms'],
        overlap_normalized_period=period_check,
        radiated_rms_pa=radiated_rms, radiated_spl_db=spl, radiated_harmonics=harmonics,
        upper_lip_rms_m=upper_rms.tolist(), lower_lip_rms_m=lower_rms.tolist(),
        lower_upper_opening_rms_ratio=float(lower_rms[1] / upper_rms[1]) if upper_rms[1] > 0 else None,
        lower_upper_motion_max_delta_m=float(np.max(abs(upper - lower))),
        gap_peak_m=float(np.max(gap)), gap_closed_fraction=float(np.mean(gap <= 0)),
        rim_contact_fraction=float(np.mean(rim_force > 0)), rim_force_peak_n=float(np.max(rim_force)),
        mouthpiece_inflow_mean_m3_s=float(np.mean(steady[:, 1])),
        jet_flow_rms_m3_s=float(np.std(steady[:, 4])),
        swept_flow_rms_m3_s=float(np.std(steady[:, 5])),
        lip_swept_flow_rms_m3_s=np.std(swept_parts, axis=0).tolist(),
        inlet_pressure_residual_pa=float(np.max(abs(acoustic_residual))),
        comparison_window_s=[middle, end], previous_window_s=[start, middle],
    )


def simulate(device, grid, load, note, mode, pressure, duration, rim_parameters, cfl, *, lower_mechanics=None):
    cup_area = float(np.pi * grid['radius'][0] ** 2)
    lips = LIPS | note['lip_parameters'] | {'cup_area': cup_area}
    lower = None if mode == 'legacy' else {'mode': mode, **(lower_mechanics or {})}
    if mode == 'rim':
        lower |= rim_parameters
    start = time.perf_counter()
    with Run(device, grid, duration, lip_hz=note['lip_frequency_hz'], pressure=pressure,
             rest_y=note['rest_y_m'], attack=note['attack_s'], attack_boost=note['attack_boost'],
             attack_decay=note['attack_decay_s'], guard=note['wave_speed_reserve'],
             hold=duration, lower_lip=lower, lip_parameters=lips, exterior_load=load,
             record_bell=True, trace_fs=TRACE_FS, cfl=cfl, **MODEL) as run:
        run.until()
        trace, velocity = run.history(), run.bell_history()
        solver = dict(time_step_s=run.dt, steps=run.steps, reconstruction_fallbacks=int(run.fallbacks))
    if not (np.isfinite(trace).all() and np.isfinite(velocity).all()):
        raise RuntimeError('The acoustic solver returned nonfinite data.')
    areas = grid['faces'][grid['bell']:]['area']
    residual = float(np.max(abs(velocity @ areas - trace[:, 9])))
    if residual >= 5e-7:
        raise RuntimeError(f'Bell integral disagrees with native flux by {residual:.3g} m³/s.')
    modal = velocity @ (load.basis * load.weights[:, None])
    wave = load.radiate(modal, TRACE_FS, angles_deg=(0.,), distance_m=RECEIVER_M)[:, 0]
    if not np.isfinite(wave).all():
        raise RuntimeError('The bell radiation solver returned nonfinite data.')
    return (inspect_trial(note, mode, pressure, duration, trace, wave, cup_area) | solver
            | dict(bell_flux_residual_m3_s=residual, compute_wall_s=time.perf_counter() - start),
            trace, wave)


def symmetry_check(free, legacy):
    free_result, free_trace, free_wave = free
    legacy_result, legacy_trace, legacy_wave = legacy

    def normalized_rms_error(new, old):
        updated, original = new.astype(np.float64), old.astype(np.float64)
        scale = np.linalg.norm(original)
        return float(np.linalg.norm(updated - original) / max(scale, 1e-12))

    return dict(
        blowing_pressure_pa=free_result['blowing_pressure_pa'],
        cup_pressure_normalized_rms_error=normalized_rms_error(free_trace[:, 0], legacy_trace[:, 0]),
        radiated_pressure_normalized_rms_error=normalized_rms_error(free_wave, legacy_wave),
        free_upper_lower_max_delta_m=float(np.max(abs(free_trace[:, 2:4] - free_trace[:, 11:13]))),
        legacy_outcome=legacy_result['outcome'],
        free_outcome=free_result['outcome'],
    )


def write_report(path, result):
    staged = path.with_suffix('.tmp')
    staged.write_text(json.dumps(result, allow_nan=False, indent=2) + '\n', encoding='utf-8')
    staged.replace(path)


def run_experiment(args):
    note = next(settings(PRESET))
    overrides = {
        'lip_frequency_hz': args.lip_hz,
        'trim_m': args.trim_m,
        'rest_y_m': args.rest_gap_um * .5e-6 if args.rest_gap_um is not None else None,
        'attack_s': args.attack_s,
        'attack_boost': args.attack_boost,
        'attack_decay_s': args.attack_decay_s,
        'wave_speed_reserve': args.wave_speed_reserve,
    }
    note.update({key: value for key, value in overrides.items() if value is not None})
    rim = dict(rim_stiffness_ratio=args.rim_stiffness_ratio, rim_damping_ratio=args.rim_damping_ratio,
               rim_preload_m=args.rim_preload_um * 1e-6)
    duration = args.duration
    grid = refined_tuba_mesh(tuple(note['valves']), tuning=note['trim_m'],
                             axial_scale=note.get('axial_scale', 1.),
                             dr=note.get('radial_spacing_m', .0075))
    load = build_load(grid)
    device = Device()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    output = args.output_dir / 'measurements.json'
    report = dict(
        gpu=device.name, note=note, rim_lip_parameters=rim, duration_s=duration,
        trace_sample_rate_hz=TRACE_FS, cell_count=len(grid['cells']), receiver_distance_m=RECEIVER_M,
        receiver_angle_deg=0., frequency_estimator='cup pressure autocorrelation, uncorrected',
        modes=args.modes, pressures_kpa=args.pressures_kpa, cfl=args.cfl, trials=[], errors=[],
    )
    write_report(output, report)
    for i, pressure_kpa in enumerate(args.pressures_kpa):
        pressure = pressure_kpa * 1000
        successful = {}
        modes = args.modes
        if i == 0 and args.symmetry_check and 'free' in modes:
            modes = [*modes, 'legacy']
        for mode in modes:
            try:
                result = simulate(device, grid, load, note, mode, pressure, duration, rim, args.cfl)
            except (RuntimeError, ValueError) as error:
                report['errors'].append(dict(lower_lip_mode=mode, blowing_pressure_pa=pressure,
                                             error=str(error)))
                print(f'{pressure_kpa:g} kPa {mode}: {error}', flush=True)
                write_report(output, report)
                continue
            row, trace, wave = result
            report['trials'].append(row)
            if i == 0 and args.symmetry_check and mode in ('free', 'legacy'):
                successful[mode] = result
            if args.save_traces:
                name = f'{pressure_kpa:g}kPa_{mode}.npz'
                np.savez_compressed(args.output_dir / name, boundary=trace, radiated_pa=wave, fs=TRACE_FS)
            frequency = row['cup_frequency_hz'] or 0.
            sound_level = row['radiated_spl_db']
            print(f'{pressure_kpa:g} kPa {mode:<6} {row["outcome"]:<10} {frequency:6.2f} Hz '
                  f'{sound_level if sound_level is not None else float("nan"):6.1f} dB SPL '
                  f'({row["compute_wall_s"]:.1f} s)', flush=True)
            if set(successful) == {'free', 'legacy'}:
                report['symmetry_check'] = symmetry_check(successful['free'], successful['legacy'])
            write_report(output, report)
    if not report['trials']:
        raise RuntimeError(f'No valid trial. See {output} for solver errors.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'output/lip_shift/tuba_pedal_cuda')
    parser.add_argument('--pressures-kpa', nargs='+', type=float, default=[3.3, 8., 12.])
    parser.add_argument('--modes', nargs='+', choices=MODES, default=list(MODES))
    parser.add_argument('--duration', type=float, default=.48)
    parser.add_argument('--lip-hz', type=float)
    parser.add_argument('--trim-m', type=float)
    parser.add_argument('--rest-gap-um', type=float)
    parser.add_argument('--attack-s', type=float)
    parser.add_argument('--attack-boost', type=float)
    parser.add_argument('--attack-decay-s', type=float)
    parser.add_argument('--wave-speed-reserve', type=float, default=2.6,
                        help='Use the refined wave-speed reserve for the pressure sweep (default: 2.6).')
    parser.add_argument('--cfl', type=float, default=.73)
    parser.add_argument('--rim-stiffness-ratio', type=float,
                        default=LOWER_LIP_DEFAULTS['rim_stiffness_ratio'])
    parser.add_argument('--rim-damping-ratio', type=float,
                        default=LOWER_LIP_DEFAULTS['rim_damping_ratio'])
    parser.add_argument('--rim-preload-um', type=float,
                        default=LOWER_LIP_DEFAULTS['rim_preload_m'] * 1e6)
    parser.add_argument('--no-symmetry-check', dest='symmetry_check', action='store_false')
    parser.add_argument('--save-traces', action='store_true')
    args = parser.parse_args()
    if not math.isfinite(args.duration) or args.duration < .30:
        parser.error('--duration must be finite and at least .30 s')
    if not all(math.isfinite(value) and value > 0 for value in args.pressures_kpa):
        parser.error('--pressures-kpa must contain positive, finite values')
    if len(set(args.modes)) != len(args.modes) or len(set(args.pressures_kpa)) != len(args.pressures_kpa):
        parser.error('Do not repeat modes or pressures')
    if not 0. < args.cfl <= 1.:
        parser.error('--cfl must be greater than zero and at most one')
    for option in ('lip_hz', 'attack_s', 'attack_decay_s', 'wave_speed_reserve'):
        value = getattr(args, option)
        if value is not None and (not math.isfinite(value) or value <= 0.):
            parser.error(f'--{option.replace("_", "-")} must be positive and finite')
    for option in ('rest_gap_um', 'attack_boost'):
        value = getattr(args, option)
        if value is not None and (not math.isfinite(value) or value < 0.):
            parser.error(f'--{option.replace("_", "-")} must be nonnegative and finite')
    try:
        pack_lower_lip({'mode': 'rim', 'rim_stiffness_ratio': args.rim_stiffness_ratio,
                        'rim_damping_ratio': args.rim_damping_ratio,
                        'rim_preload_m': args.rim_preload_um * 1e-6}, LIPS['quality'])
    except ValueError as error:
        parser.error(str(error))
    run_experiment(args)


if __name__ == '__main__':
    main()
