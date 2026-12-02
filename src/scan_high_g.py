"""Compare specified high-G register choices on trumpet and trombone."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import csv
from functools import cache
import gzip
import json
import math
from pathlib import Path

from axisymmetric_cuda import Device, Run, TRUMPET_LIPS
from lip_shift_sweep_metrics import classify_trial
import playability_bore as bore
import playability_lips as lips
from render_trumpet_bach5c import MODEL as TRUMPET_MODEL, physical_note
from render_trumpet_bell import build_load
from trombone_axisymmetric import LIPS as TROMBONE_LIPS, refined_trombone_mesh, slide_travel
from trumpet import ROOT, np
from scipy.optimize import brentq, minimize_scalar

TRUMPET_TRIM = -.023
TROMBONE_TRIM = 0.
TROMBONE_MODEL = dict(thermoviscous=True, radiation_order=2, reservoir_inflow=True)
ARCHIVE = ROOT / 'docs/results/playability/allbrass_playability_trials.csv.gz'
REFERENCE_NAMES = {'F5':'trumpet_f5', 'G5':'trumpet_g5','A5':'trumpet_a5'}
THRESHOLD_NOTES = ('Eb5', 'F5', 'G5')
PRESSURES = tuple(float(p) for p in lips.PRESSURES)


def pitch(midi):
    return 440. * 2**((midi-69)/12)


@cache
def trombone_geometry(position):
    mesh = refined_trombone_mesh(position, tuning=TROMBONE_TRIM)
    return mesh, build_load(mesh), TROMBONE_LIPS | {'cup_area': float(np.pi*mesh['radius'][0]**2)}


def passive_peak(mesh, estimate, half_band):
    def height(hz):
        return abs(bore.trumpet_impedance(mesh, np.array([hz]))[0])
    result = minimize_scalar(lambda x:-height(x), bounds=(estimate-half_band,estimate+half_band),
                             method='bounded', options={'xatol':1e-5})
    return float(result.x),float(-result.fun)


def short_second():
    target=pitch(67)
    def frequency(position):
        mesh, _, _ = trombone_geometry(position)
        expected=7*pitch(34)*2**(-(position-1)/12)
        return passive_peak(mesh,expected,17.)[0]
    position=brentq(lambda p:frequency(p)-target,1.,2.,xtol=1e-7)
    return dict(position=float(position), travel_mm=1000.*slide_travel(position),
                passive_peak_hz=frequency(position), first_peak_hz=frequency(1.),
                second_peak_hz=frequency(2.))


def read_archive(path):
    refs={}
    opener=gzip.open if path.suffix=='.gz' else open
    with opener(path,'rt',encoding='utf-8-sig',newline='') as handle:
        for row in csv.DictReader(handle):
            note=row['note']
            if row['instrument'] != 'trumpet' or note not in set(REFERENCE_NAMES) | set(THRESHOLD_NOTES):
                continue
            keys=('target_hz','lip_frequency_hz','blowing_pressure_pa','audio_frequency_hz',
                  'pitch_error_cents','target_passive_peak_hz','other_passive_peak_hz')
            data={key:float(row[key]) if row[key] else None for key in keys}
            refs.setdefault(note,[]).append(dict(outcome=row['outcome'],**data))
    for note in set(REFERENCE_NAMES) | set(THRESHOLD_NOTES):
        if len(refs.get(note, ())) != len(PRESSURES) * len(lips.LIP_RATIOS):
            raise ValueError(f'Expected a complete trumpet pressure grid for {note}: {path}')
    return refs


def summarize_onsets(archive):
    notes = {}
    for note in THRESHOLD_NOTES:
        rows = archive[note]
        by_tolerance = {}
        for tolerance in (75, 50, 25):
            hits = [row for row in rows
                    if row['outcome'] in ('target', 'other') and row['pitch_error_cents'] is not None
                    and abs(row['pitch_error_cents']) <= tolerance]
            counts = Counter(row['blowing_pressure_pa'] for row in hits)
            first = min(counts, default=None)
            by_tolerance[str(tolerance)] = dict(
                minimum_pressure_kpa=first / 1000 if first is not None else None,
                successful_lip_frequencies_hz=sorted(row['lip_frequency_hz'] for row in hits
                                                     if row['blowing_pressure_pa'] == first),
                success_count_by_pressure_kpa={f'{p / 1000:g}': counts[p] for p in PRESSURES},
            )
        notes[note] = dict(target_hz=rows[0]['target_hz'], trial_count=len(rows),
                           by_pitch_tolerance_cents=by_tolerance)
    return dict(instrument='trumpet', pitch_reference='concert', initial_state='rest', notes=notes)


def archived_cases(archive):
    return [dict(id=case_id, group='trumpet', note=note, label=note,
                 target_hz=archive[note][0]['target_hz'], trials=archive[note], trim_m=TRUMPET_TRIM,
                 source='archived matched weak-pulse sweep')
            for note, case_id in REFERENCE_NAMES.items()]


def filter_for(case, mesh, load, output, gpu):
    path=output/(case['id']+'_reflection.npz')
    if path.is_file():
        with np.load(path) as f:
            if str(f['case_id'])!=case['id'] or float(f['position'])!=case['position']:
                raise ValueError(f'Cached filter does not match current calibration: {path}')
            return {key:f[key] for key in ('fir','fs','zc','peaks')}
    values=bore.weak_pulse_response(gpu(),mesh,load,28.,trumpet_profile=True)
    np.savez(path,case_id=case['id'],position=case['position'],**values)
    return values


def scan_case(case, gpu, output, workers):
    mesh, load, model = trombone_geometry(case['position'])
    filt = filter_for(case, mesh, load, output, gpu)
    fs,zc=int(filt['fs']),float(filt['zc'])
    target=case['target_hz']
    constants=tuple(model[key] for key in lips.LIP_KEYS)
    settings=[(round(float(target*ratio),5),p) for p in PRESSURES for ratio in lips.LIP_RATIOS]

    def simulate(point):
        frequency,pressure=point
        wave=lips.coupled_cup(filt['fir'],zc,lips.DURATION,fs,frequency,pressure,
                              lips.REST,lips.ATTACK,lips.BOOST,lips.DECAY,*constants,1.,0.)
        return lips.evaluate(case['note'],target,frequency,pressure,wave,fs,filt['peaks'],32.)

    first=simulate(settings[0])
    with ThreadPoolExecutor(max_workers=workers) as pool:
        rows=[first,*pool.map(simulate,settings[1:])]
    print(case['id'],len(rows),dict(Counter(row['outcome'] for row in rows)),flush=True)
    return case | {'trials':rows,'source':'new weak-pulse sweep',
                   'largest_reflection':float(np.max(abs(np.fft.rfft(filt['fir'],bore.NFFT))))}


def save(path,payload):
    staged=path.with_suffix('.writing')
    staged.write_text(json.dumps(payload,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    staged.replace(path)


def run_scan(args):
    file=args.output_dir/'high_g_results.json'
    archive = read_archive(args.archive)
    save(args.output_dir / 'eb_f_g_onset.json', summarize_onsets(archive))
    if file.is_file():
        report=json.loads(file.read_bytes())
    else:
        slide=short_second()
        report=dict(cases=archived_cases(archive),validation=[],slide_seventh=slide,
                    scan=dict(duration_s=lips.DURATION,pressure_kpa=[p/1000 for p in PRESSURES],
                              lip_relative_frequencies=lips.LIP_RATIOS.tolist(),rest_gap_parameter_m=lips.REST,
                              attack_s=lips.ATTACK,boost=lips.BOOST,decay_s=lips.DECAY,
                              pitch_tolerance_cents=lips.PITCH_TOLERANCE_CENTS))
        save(file,report)
    slide=report['slide_seventh']
    print('Calibrated short second:',slide,flush=True)

    descriptions=(('trombone_g4_7','G4',67,slide['position'],7,'G4 第7倍音'),
                  ('trombone_g4_8','G4',67,4.,8,'G4 第8倍音'),
                  ('trombone_f4','F4',65,1.,6,'F4'),
                  ('trombone_a4','A4',69,2.,8,'A4'))
    gpu=cache(Device)
    completed={c['id'] for c in report['cases']}
    for case_id,note,midi,position,partial,label in descriptions:
        if case_id in completed:
            continue
        case=dict(id=case_id,group='trombone',note=note,label=label,target_hz=pitch(midi),
                  position=position,slide_mm=1000*slide_travel(position),partial=partial,trim_m=TROMBONE_TRIM)
        report['cases'].append(scan_case(case,gpu,args.output_dir,args.workers))
        save(file,report)


def candidate_points(case):
    rows=case['trials']
    selected=[]
    for pressure in (10000.,12000.):
        tested=sorted((row for row in rows if row['blowing_pressure_pa']==pressure),
                      key=lambda row:row['lip_frequency_hz'])
        successful=[r for r in tested if r['outcome']=='target']
        if successful:
            center=float(np.median([r['lip_frequency_hz'] for r in successful]))
            selected.append(min(successful,key=lambda r:abs(r['lip_frequency_hz']-center)))
            if pressure==12000.:
                failed=[r for r in tested if r['outcome'] not in ('target','invalid')]
                if failed:
                    selected.append(min(failed,key=lambda r:min(abs(r['lip_frequency_hz']-s['lip_frequency_hz'])
                                                               for s in successful)))
    return selected


def solve_direct(device,case,point):
    target=case['target_hz']
    if case['group']=='trumpet':
        _,mesh=physical_note(dict(valves_semitones=(1,2),tuning_m=TRUMPET_TRIM))
        load=build_load(mesh)
        config=TRUMPET_MODEL | {'lip_parameters': TRUMPET_LIPS | TRUMPET_MODEL.get('lip_parameters',{})
                                | {'cup_area': float(np.pi*mesh['radius'][0]**2)}}
    else:
        mesh,load,mechanics=trombone_geometry(case['position'])
        config=TROMBONE_MODEL | {'lip_parameters':mechanics}
    fs=96000
    metadata=dict(case_id=case['id'],target_hz=target,lip_frequency_hz=point['lip_frequency_hz'],
                  blowing_pressure_pa=point['blowing_pressure_pa'],previous_window_s=[.23,.35],
                  comparison_window_s=[.35,.47],predicted_outcome=point['outcome'])
    errors=[]
    for guard,cfl in ((2.25,.73),(2.8,.55)):
        try:
            with Run(device,mesh,lips.DURATION,lip_hz=point['lip_frequency_hz'],pressure=point['blowing_pressure_pa'],
                     rest_y=lips.REST,attack=lips.ATTACK,attack_boost=lips.BOOST,attack_decay=lips.DECAY,
                     hold=lips.DURATION,guard=guard,cfl=cfl,trace_fs=fs,exterior_load=load,
                     record_bell=True,**config) as run:
                run.until()
                trace=run.history()
                velocity=run.bell_history()
                dt=run.dt
            modal=velocity @ (load.basis*load.weights[:,None])
            wave=load.radiate(modal,fs,angles_deg=(0.,),distance_m=1.)[:,0]
            return metadata | classify_trial(metadata,trace,wave,fs) | dict(time_step_s=dt,solver_retries=errors)
        except RuntimeError as error:
            errors.append(str(error))
    return metadata | dict(outcome='invalid',solver_retries=errors)


def run_validation(args):
    file=args.output_dir/'high_g_results.json'
    report=json.loads(file.read_bytes())
    device=Device()
    completed={(r['case_id'],r['lip_frequency_hz'],r['blowing_pressure_pa']) for r in report['validation']}
    for case in report['cases']:
        if case['id'] not in ('trumpet_g5','trombone_g4_7'):
            continue
        for point in candidate_points(case):
            key=(case['id'],point['lip_frequency_hz'],point['blowing_pressure_pa'])
            if key in completed:
                continue
            result=solve_direct(device,case,point)
            report['validation'].append(result)
            save(file,report)
            print('nonlinear',key,point['outcome'],result['outcome'],result.get('fundamental_hz'),flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive',type=Path,default=ARCHIVE)
    parser.add_argument('--output-dir',type=Path,default=ROOT/'output/high_g_playability')
    parser.add_argument('--workers',type=int,default=6)
    parser.add_argument('--validate',action='store_true')
    args=parser.parse_args()
    if args.workers < 1:
        parser.error('--workers must be positive.')
    args.output_dir.mkdir(exist_ok=True,parents=True)
    if args.validate:
        run_validation(args)
    else:
        run_scan(args)


if __name__=='__main__':
    main()
