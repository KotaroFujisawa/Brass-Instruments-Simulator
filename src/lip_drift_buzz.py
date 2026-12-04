"""Simulate a controlled change of lip resonances at fixed blowing pressure."""

import argparse
import ctypes as ct
from dataclasses import dataclass
from functools import cache
import json
from math import cos, isfinite, pi
from pathlib import Path

from axisymmetric_cuda import Config, Device, Run
from render_trumpet_bell import build_load
from trumpet import ROOT, np
from verify_doublebuzz import TARGETS as BASE_TARGETS, TRACE_FS, geometry, save_json


TARGETS = BASE_TARGETS | {'tuba': 110. * 2.**(1./12.)}
MODES = ('fixed', 'lower_only', 'common')


@dataclass(frozen=True)
class Study:
    instrument: str
    upper_hz: float
    start_ratio: float
    changed_ratio: float
    pressure_kpa: float
    rest_um: float
    upper_q: float
    lower_q: float
    lower_mass_ratio: float
    seconds: float
    change_times_s: tuple
    attack_s: float
    attack_boost: float
    attack_decay_s: float
    guard: float
    cfl: float = .73

    def __post_init__(self):
        if self.instrument not in TARGETS:
            raise ValueError('Unsupported instrument.')
        points = self.change_times_s
        if len(points) != 4 or not .20 <= points[0] < points[1] < points[2] < points[3] <= self.seconds - .20:
            raise ValueError('Expected four ordered change times and at least .20 s after recovery.')
        values = (self.upper_hz, self.start_ratio, self.changed_ratio, self.pressure_kpa, self.rest_um,
                  self.upper_q, self.lower_q, self.lower_mass_ratio, self.seconds,
                  self.attack_s, self.attack_decay_s, self.guard, self.cfl)
        if any(not isfinite(v) or v <= 0. for v in values):
            raise ValueError('Model parameters must be finite and positive.')
        if not isfinite(self.attack_boost) or self.attack_boost < 0.:
            raise ValueError('Attack boost must be finite and nonnegative.')

    def frequencies(self, mode, blend):
        ratio = self.start_ratio + blend * (self.changed_ratio - self.start_ratio)
        if mode == 'common':
            return self.upper_hz * ratio / self.start_ratio, self.upper_hz * ratio
        return self.upper_hz, self.upper_hz * ratio


@cache
def instrument_geometry(instrument):
    if instrument != 'tuba':
        return geometry(instrument)
    from render_tuba_scale import LIPS, MODEL
    from tuba_axisymmetric import refined_tuba_mesh
    mesh = refined_tuba_mesh(tuning=-.050)
    lips = LIPS | {'mass_product': 5.75, 'cup_area': float(np.pi * mesh['radius'][0]**2)}
    return mesh, build_load(mesh), MODEL | {'lip_parameters': lips}


def upload_resonances(run, upper, lower, mass_product):
    for field, value in (('lip_hz', upper), ('lower_frequency_ratio', lower/upper),
                         ('lip_mass_product', mass_product)):
        parameter = ct.c_double(value)
        address = run.config.value + getattr(Config, field).offset
        run.device.call('cuMemcpyHtoD_v2', address, ct.byref(parameter), ct.sizeof(parameter))


def advance(run, study, mode, mass_product, seconds):
    initial = study.frequencies(mode, 0.)
    profile = [(0., *initial)]
    if mode == 'fixed':
        run.until()
        return np.asarray(profile + [(seconds, *initial)])
    begin, down, up, end = study.change_times_s
    run.until(begin)
    for left, right, rising, ramp in ((begin, down, True, True), (down, up, False, False),
                                       (up, end, False, True)):
        intervals = max(1, round((right-left)/.005)) if ramp else 1
        for i in range(intervals):
            t = left + (right-left)*i/intervals
            fraction = .5 - .5*cos(pi*i/intervals)
            blend = (fraction if rising else 1.-fraction) if ramp else 1.
            upper, lower = study.frequencies(mode, blend)
            # The kernel represents effective mass with mass_product / upper frequency.
            upload_resonances(run, upper, lower, mass_product * upper / study.upper_hz)
            profile.append((t, upper, lower))
            run.until(left + (right-left)*(i+1)/intervals)
    upload_resonances(run, *initial, mass_product)
    profile.extend(((end, *initial), (seconds, *initial)))
    run.until()
    return np.asarray(profile)


def simulate(device, study, mode, *, seconds=None):
    if mode not in MODES:
        raise ValueError('Unrecognized control trajectory.')
    duration = study.seconds if seconds is None else seconds
    if seconds is not None and (mode != 'fixed' or not isfinite(seconds) or seconds <= .35):
        raise ValueError('Only fixed settings support a shorter pilot.')
    mesh, load, config = instrument_geometry(study.instrument)
    lips = config['lip_parameters'] | {'quality': study.upper_q}
    lower = {'mode': 'free', 'frequency_ratio': study.start_ratio,
             'quality': study.lower_q, 'mass_ratio': study.lower_mass_ratio}
    with Run(device,mesh,duration,lip_hz=study.upper_hz,pressure=study.pressure_kpa*1000.,
             hold=duration,rest_y=study.rest_um*1.e-6,attack=study.attack_s,
             attack_boost=study.attack_boost,attack_decay=study.attack_decay_s,guard=study.guard,
             cfl=study.cfl,trace_fs=TRACE_FS,exterior_load=load,record_bell=True,
             lower_lip=lower,**(config|{'lip_parameters':lips})) as run:
        profile = advance(run,study,mode,lips['mass_product'],duration)
        trace, bell = run.history(), run.bell_history()
        dt, fallbacks = run.dt, int(run.fallbacks)
    modal = bell @ (load.basis * load.weights[:,None])
    wave = load.radiate(modal, TRACE_FS, angles_deg=(0.,),distance_m=1.)[:,0]
    if not np.isfinite(trace).all() or not np.isfinite(wave).all():
        raise RuntimeError('Nonfinite sound or lip motion.')
    return dict(cup_pa=trace[:,0],radiated_pa=wave,mouth_pa=trace[:,6],
                upper_y_m=trace[:,3],lower_y_m=trace[:,12],fs=TRACE_FS,profile=profile), dt, fallbacks


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cases',type=Path,default=ROOT/'data/lip_drift_cases.json')
    parser.add_argument('--output-dir',type=Path,default=ROOT/'output/lip_drift_buzz')
    parser.add_argument('--case',action='append')
    parser.add_argument('--mode',choices=MODES,action='append')
    parser.add_argument('--pilot',type=float,help='Duration of a fixed-setting pilot.')
    args=parser.parse_args()
    settings=json.loads(args.cases.read_bytes())
    cases=args.case or list(settings)
    if any(name not in settings or not name.replace('_','').isalnum() for name in cases):
        parser.error('Unknown case ID.')
    modes=args.mode or (('fixed',) if args.pilot is not None else MODES)
    if args.pilot is not None and tuple(modes) != ('fixed',):
        parser.error('Pilots can run only in fixed mode.')
    args.output_dir.mkdir(parents=True,exist_ok=True)
    device=Device()
    for case in cases:
        study=Study(**settings[case])
        for mode in modes:
            name=f'{case}_{mode}'
            if args.pilot is not None:
                name += f'_pilot_{round(1000*args.pilot)}ms'
            report_path=args.output_dir/f'{name}.json'
            expected={'case':settings[case],'id':case,'mode':mode,'pilot_seconds':args.pilot}
            if report_path.is_file():
                row=json.loads(report_path.read_bytes())
                if any(row.get(key)!=value for key,value in expected.items()):
                    raise ValueError(f'Existing settings differ for {name}')
                if (args.output_dir/f'{name}.npz').is_file() or 'error' in row:
                    continue
            try:
                data,dt,fallbacks=simulate(device,study,mode,seconds=args.pilot)
            except RuntimeError as error:
                save_json(report_path,expected|{'error':str(error)})
                print(name,str(error),flush=True)
                continue
            np.savez_compressed(args.output_dir/f'{name}.npz',**data)
            save_json(report_path,expected|{'dt_s':dt,'fallbacks':fallbacks})
            print(name,'saved',dt,fallbacks,flush=True)


if __name__=='__main__':
    main()
