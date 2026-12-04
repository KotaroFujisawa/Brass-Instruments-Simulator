"""Measure simultaneous lip frequencies and bell radiation during the drift cases."""

import argparse
import json
from pathlib import Path

from doublebuzz_metrics import _period_correlation, _spectral_peaks
from lip_drift_buzz import TARGETS
from trumpet import ROOT, np, signal
from scipy.io import wavfile
from verify_doublebuzz import save_json


SECOND_BANDS = {'trumpet': (372., 438.), 'trombone': (155., 190.), 'tuba': (74., 104.)}
SIGNALS = ('cup_pa', 'radiated_pa', 'upper_y_m', 'lower_y_m')


def band_peak(peaks, low, high):
    return next((peak for peak in peaks if low <= peak[0] <= high), None)


def pair_features(main, second, upper, lower, radiated, regular_hz, rms):
    if not main or not second:
        return None, None, False
    f1, a1 = main
    f2, a2 = second
    ratio = a2/a1
    tolerance = max(2.5, .01*f1)
    related_sum = band_peak(radiated, f1+f2-tolerance, f1+f2+tolerance)
    if not upper or not lower:
        return ratio, related_sum, False
    both = (abs(upper[0]-f1)<=tolerance and abs(lower[0]-f2)<=tolerance
            or abs(lower[0]-f1)<=tolerance and abs(upper[0]-f2)<=tolerance)
    biggest = radiated[0][1]
    split = bool(rms >= .004 and .20 <= ratio <= 5. and min(a1,a2) >= .15*biggest
                 and regular_hz is None and both and abs(f1-f2)>2.*tolerance
                 and related_sum and related_sum[1] >= .08*biggest)
    return ratio, related_sum, split


def measure_window(signals, fs, instrument, start, stop):
    first, last = round(start * fs), round(stop * fs)
    spectral_lines = {}
    far = None
    for key in SIGNALS:
        signal = signals[key][first:last].astype(float)
        signal -= signal.mean()
        spectral_lines[key] = [peak for peak in _spectral_peaks(signal, fs) if peak[0] >= 24.]
        if key == 'radiated_pa':
            far = signal
    radiated = spectral_lines['radiated_pa']
    biggest = radiated[0][1] if radiated else 0.
    target = TARGETS[instrument]
    tolerance = 2.**(75./1200.)
    main = band_peak(radiated, target/tolerance, target*tolerance)
    second = band_peak(radiated, *SECOND_BANDS[instrument])
    upper = next(iter(spectral_lines['upper_y_m']), None)
    lower = next(iter(spectral_lines['lower_y_m']), None)
    if upper is None or lower is None:
        upper = lower = None
    related_sum = None
    regular_hz = None
    rms = float(np.std(far))
    if rms >= .004:
        for f, amplitude in sorted(radiated):
            if .50*target <= f <= 1.13*target and amplitude >= .07*biggest:
                if _period_correlation(far, fs/f) >= .955:
                    regular_hz = f
                    break
    ratio, related_sum, split = pair_features(main,second,upper,lower,radiated,regular_hz,rms)
    off_target = None
    # A common change can create two components whose upper line misses B-flat.
    if not split and second and upper and lower:
        for high_lip, low_lip in ((upper,lower),(lower,upper)):
            f = high_lip[0]
            width = max(2.5, .01*target)
            if not (.73*target <= f <= 1.16*target and f > second[0]+2.*width
                    and abs(low_lip[0]-second[0]) <= width):
                continue
            peak = band_peak(radiated,f-width,f+width)
            if peak and not target/tolerance <= peak[0] <= target*tolerance:
                alternate_ratio, alternate_sum, passes = pair_features(peak,second,upper,lower,radiated,regular_hz,rms)
                if passes:
                    off_target = {'main':peak,'secondary':second,'secondary_over_main':alternate_ratio,
                                  'sum_peak':alternate_sum}
                    break
    return {'window_s':[float(start),float(stop)],'rms_pa':rms,'main':main,'secondary':second,
            'secondary_over_main':ratio,'sum_peak':related_sum,'upper_lip':upper,'lower_lip':lower,
            'ordinary_frequency_hz':regular_hz,'split':split,'off_target_pair':off_target,
            'strongest_radiation':radiated[:6]}


def analyze_case(path, info):
    with np.load(path,allow_pickle=False) as arrays:
        fs=int(arrays['fs'])
        duration=len(arrays['radiated_pa'])/fs
        fields={key:arrays[key] for key in SIGNALS}
        pressure_pa=arrays['mouth_pa']
        profile=arrays['profile'].tolist()
    case=info['case']
    instrument=case['instrument']
    begin, down, up, end = case['change_times_s']
    phase_intervals = {
        'before':(begin-.31,begin-.025),
        'shifted_early':(down+.06,min(down+.29,up-.025)),
        'shifted_late':(max(down+.03,up-.30),up-.025),
        'after':(max(end+.04,duration-.32),duration-.035),
    }
    if info.get('pilot_seconds') is not None:
        phase_intervals={'late':(max(.25,duration-.35),duration-.04)}
    mouth_end_attack=case['attack_s']+case['attack_decay_s']+.02
    settled=pressure_pa[round(mouth_end_attack*fs):]
    pressure_error=float(np.max(abs(settled-1000.*case['pressure_kpa'])))
    if pressure_error > .01:
        raise ValueError(f'Unexpected drift of the set blowing pressure in {path.name}.')
    phases={name:measure_window(fields,fs,instrument,*interval)
            for name,interval in phase_intervals.items()}
    track=[]
    if info.get('pilot_seconds') is None:
        for time in np.arange(.30,duration-.12,.025):
            item=measure_window(fields,fs,instrument,time-.11,time+.11)
            track.append({key:item[key] for key in ('main','secondary','secondary_over_main','split',
                                                    'ordinary_frequency_hz','upper_lip','lower_lip','off_target_pair')}
                         | {'time_s':round(float(time),5)})
    qualifying=[point['time_s'] for point in track if point['split']]
    off_target = [point['time_s'] for point in track if point['off_target_pair']]
    return info | {'phases':phases, 'profile':profile, 'track':track, 'duration_s':duration,
                   'set_pressure_error_pa':pressure_error,
                   'qualifying_window_centers_s':qualifying, 'off_target_window_centers_s':off_target}



def listening_clip(path, audio_fs):
    with np.load(path,allow_pickle=False) as fields:
        pressure = fields['radiated_pa'].astype(float)
        fs = int(fields['fs'])
    if fs != 2*audio_fs:
        raise ValueError(f'Unexpected sample rate in {path.name}.')
    wave = signal.resample_poly(pressure,1,2)
    length = round(.014*audio_fs)
    envelope = .5 - .5*np.cos(np.linspace(0.,np.pi,length))
    wave[:length] *= envelope
    wave[-length:] *= envelope[::-1]
    return wave


def export_audio(data, input_dir, audio_dir):
    audio_dir.mkdir(parents=True,exist_ok=True)
    rate=48000
    for case in {row['id'] for row in data.values()}:
        names=[f'{case}_common',f'{case}_lower_only']
        if any('phases' not in data.get(name,{}) for name in names):
            continue
        clips=[listening_clip(input_dir/f'{name}.npz',rate) for name in names]
        peak=max(float(np.max(np.abs(wave))) for wave in clips)
        if not np.isfinite(peak) or not peak:
            raise ValueError(f'No finite audio for {case}')
        compare=np.concatenate((clips[0],np.zeros(round(.30*rate)),clips[1]))
        pcm=np.rint(compare*(.90*32767./peak)).astype('<i2')
        wavfile.write(audio_dir/f'{case}_lip_drift_comparison.wav',rate,pcm)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input-dir',type=Path,default=ROOT/'output/lip_drift_buzz')
    parser.add_argument('--output-dir',type=Path,default=ROOT/'output/lip_drift_buzz')
    parser.add_argument('--audio-dir',type=Path,help='Optional directory for matched listening WAVs.')
    args=parser.parse_args()
    data={}
    for metadata in sorted(args.input_dir.glob('*.json')):
        info=json.loads(metadata.read_bytes())
        if not isinstance(info,dict) or 'case' not in info or 'mode' not in info:
            continue
        path=metadata.with_suffix('.npz')
        entry=analyze_case(path,info) if path.is_file() else info
        data[metadata.stem]=entry
        for phase, result in entry.get('phases',{}).items():
            print(metadata.stem,phase,result['ordinary_frequency_hz'],result['main'],result['secondary'],
                  result['secondary_over_main'],result['split'],flush=True)
    if not data:
        parser.error('No simulation outputs were found.')
    args.output_dir.mkdir(parents=True,exist_ok=True)
    save_json(args.output_dir/'summary.json',data)
    if args.audio_dir:
        export_audio(data,args.input_dir,args.audio_dir)


if __name__=='__main__':
    main()
