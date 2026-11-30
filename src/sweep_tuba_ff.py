"""Run and classify the axisymmetric nonlinear tuba pedal B-flat sweep."""
import argparse
from itertools import product
import json
from pathlib import Path

from axisymmetric_cuda import Device, LOWER_LIP_DEFAULTS
from render_trumpet_bell import build_load
from render_tuba_scale import PRESET, settings
from tuba_axisymmetric import refined_tuba_mesh
from trumpet import ROOT, np
from verify_lip_shift import TRACE_FS, simulate, write_report


MODES = ('free', 'rim')
PRESSURES = (8., 8.5, 9., 9.5, 10., 10.5, 11., 11.5, 12.)
FREQUENCIES = (48., 52., 56., 60.3, 64.)
RIM = {key:value for key,value in LOWER_LIP_DEFAULTS.items() if key.startswith('rim_')}
DURATION = .48
BASE_CFL = .73
BASE_RESERVE = 2.6


def key(row):
    return (row['lower_lip_mode'], row['blowing_pressure_pa'], row['lip_frequency_hz'])


def waveform_path(output, condition):
    mode, pa, hz = condition
    return output / 'waves' / f'{pa / 1000:g}kPa_{hz:g}Hz_{mode}.npz'


def initial_note():
    return next(settings(PRESET)) | {'wave_speed_reserve': BASE_RESERVE}


def save_trial(output, report, row, trace=None, wave=None):
    if trace is not None:
        path = waveform_path(output, key(row))
        temp = path.with_suffix('.tmp.npz')
        np.savez_compressed(temp, cup_pa=trace[:, 0], radiated_pa=wave, fs=TRACE_FS)
        temp.replace(path)
    report['trials'].append(row)
    write_report(output / 'raw_sweep.json', report)


def add_seeds(output, report, paths):
    completed = {key(row) for row in report['trials']}
    for path in paths:
        seed = json.loads((path / 'measurements.json').read_bytes())
        if (seed['note'] != report['note'] or seed['duration_s'] != DURATION
                or seed['trace_sample_rate_hz'] != TRACE_FS or seed['receiver_distance_m'] != 1.
                or not all(np.isclose(seed['rim_lip_parameters'][name],value,rtol=1e-12,atol=0.)
                           for name,value in report['rim_lip_parameters'].items())
                or seed['receiver_angle_deg'] != 0.):
            raise ValueError(f'Existing trials use different physical parameters: {path}')
        hz = seed['note']['lip_frequency_hz']
        for row in seed['trials']:
            mode, pa = row['lower_lip_mode'], row['blowing_pressure_pa']
            condition = (mode, pa, hz)
            if mode not in MODES or condition in completed:
                continue
            trace_file = path / f'{pa / 1000:g}kPa_{mode}.npz'
            with np.load(trace_file) as data:
                if int(data['fs']) != TRACE_FS:
                    raise ValueError(f'Unexpected trace rate: {trace_file}')
                save_trial(output, report, row | {'lip_frequency_hz': hz,
                                                  'source': 'archived finer time step',
                                                  'cfl': seed['cfl'],
                                                  'wave_speed_reserve': seed['note']['wave_speed_reserve']},
                           data['boundary'], data['radiated_pa'])
            completed.add(condition)
            print('reused', pa / 1000, hz, mode, flush=True)


def run(args):
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / 'waves').mkdir(exist_ok=True)
    output = args.output_dir
    note = initial_note()
    filename = output / 'raw_sweep.json'
    if filename.is_file():
        report = json.loads(filename.read_bytes())
        if (report['note'] != note or report['duration_s'] != DURATION
                or report.get('lower_fixed_hz') != args.lower_hz):
            raise ValueError('The existing sweep concerns another geometry or duration.')
    else:
        report = dict(note=note, modes=list(MODES), duration_s=DURATION, sample_rate_hz=TRACE_FS,
                      rim_lip_parameters=RIM, lower_fixed_hz=args.lower_hz,
                      pressures_kpa=[], lip_frequencies_hz=[], trials=[])
    if args.seed:
        add_seeds(output, report, args.seed)
    report['pressures_kpa'] = sorted(set(report['pressures_kpa']) | set(args.pressures_kpa))
    report['lip_frequencies_hz'] = sorted(set(report['lip_frequencies_hz']) | set(args.lip_hz))
    write_report(filename, report)

    complete = {key(row) for row in report['trials']}
    tasks = [(mode, 1000 * pressure, hz)
             for pressure,hz,mode in product(args.pressures_kpa, args.lip_hz, MODES)
             if (mode, 1000 * pressure, hz) not in complete]
    if not tasks:
        return
    grid = refined_tuba_mesh(tuple(note['valves']), tuning=note['trim_m'],
                             axial_scale=note.get('axial_scale', 1.),
                             dr=note.get('radial_spacing_m', .0075))
    load = build_load(grid)
    device = Device()
    report['gpu'] = device.name
    report['cell_count'] = len(grid['cells'])
    for index,(mode,pa,hz) in enumerate(tasks,1):
        # The effective unconstrained lip mass is proportional to 1 / frequency.
        lower_mechanics = None
        if args.lower_hz is not None:
            lower_mechanics = dict(frequency_ratio=args.lower_hz / hz, mass_ratio=hz / args.lower_hz)
        errors = []
        for reserve,cfl in ((BASE_RESERVE,args.cfl),(3.2,.50)):
            setting = note | {'lip_frequency_hz': hz, 'wave_speed_reserve': reserve}
            try:
                row, trace, wave = simulate(device, grid, load, setting, mode, pa, DURATION, RIM, cfl,
                                              lower_mechanics=lower_mechanics)
            except RuntimeError as error:
                errors.append(str(error))
                continue
            row.update(lip_frequency_hz=hz, source='nonlinear GPU',
                       cfl=cfl,wave_speed_reserve=reserve, solver_retries=errors)
            save_trial(output, report, row, trace, wave)
            print(f'{index}/{len(tasks)} {pa/1000:g} kPa {hz:g} Hz {mode}: {row["outcome"]}'
                  f' ({row["compute_wall_s"]:.1f} s)', flush=True)
            break
        else:
            save_trial(output, report, dict(lower_lip_mode=mode, blowing_pressure_pa=pa,
                                            lip_frequency_hz=hz, outcome='invalid', solver_retries=errors))
            print(f'{index}/{len(tasks)} {pa/1000:g} kPa {hz:g} Hz {mode}: invalid',flush=True)


def assess(output):
    from lip_shift_sweep_metrics import classify_trial

    report = json.loads((output / 'raw_sweep.json').read_bytes())
    for row in report['trials']:
        if row['outcome'] == 'invalid':
            continue
        path = waveform_path(output, key(row))
        with np.load(path) as fields:
            validated = classify_trial(row, fields['cup_pa'][:, None],
                                       fields['radiated_pa'], int(fields['fs']))
        row['legacy_outcome'] = row['outcome']
        row.update(validated)
    write_report(output / 'sweep.json', report)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir',type=Path,default=ROOT/'output/tuba_ff_sweep')
    parser.add_argument('--pressures-kpa',nargs='+',type=float,default=PRESSURES)
    parser.add_argument('--lip-hz',nargs='+',type=float,default=FREQUENCIES)
    parser.add_argument('--cfl',type=float,default=BASE_CFL)
    parser.add_argument('--lower-hz',type=float,help='Keep the free lower lip at this resonance and reference mass.')
    parser.add_argument('--seed',type=Path,nargs='*',default=[])
    parser.add_argument('--assess',action='store_true')
    args=parser.parse_args()
    if args.assess:
        assess(args.output_dir)
        return
    if not all(8. <= p <= 12. for p in args.pressures_kpa):
        parser.error('This sweep uses blowing pressure from 8 through 12 kPa.')
    if not all(np.isfinite(f) and f > 0. for f in args.lip_hz) or not 0. < args.cfl <= 1.:
        parser.error('Lip frequencies and CFL must be positive; CFL must not exceed one.')
    if args.lower_hz is not None and (not np.isfinite(args.lower_hz) or args.lower_hz <= 0. or args.seed):
        parser.error('A fixed lower-lip resonance must be positive and uses no archived seeds.')
    args.pressures_kpa = list(dict.fromkeys(args.pressures_kpa))
    args.lip_hz = list(dict.fromkeys(args.lip_hz))
    run(args)


if __name__=='__main__':
    main()
