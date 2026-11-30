"""Classify sustained brass notes without promoting a period multiple to a pitch."""
import math

from trumpet import np, signal
from verify_lip_shift import (
    CUP_RMS_MIN_PA, MAX_WINDOW_CHANGE_CENTS, PERIODICITY_MIN, REFERENCE_PA,
    TARGET_TOLERANCE_CENTS,
)


MIN_HZ = 18.
MAX_HZ = 1100.
NEAR_MAX_CORRELATION = .03
SUBHARMONIC_MIN_RATIO = .10
MAX_SIGNAL_DISAGREEMENT_CENTS = 30.


def cents(frequency, reference):
    return 1200. * math.log2(frequency / reference)


def peak_offset(values, index):
    left, center, right = values[index - 1:index + 2]
    curvature = left - 2. * center + right
    return .5 * (left - right) / curvature if curvature else 0.


def spectral_amplitude(weighted, time, frequency):
    return abs(np.dot(weighted, np.exp(-2.j * np.pi * frequency * time)))


def has_whole_cycles(component_hz, repetition_hz):
    cycles = round(component_hz / repetition_hz)
    return cycles >= 1 and abs(cents(component_hz, cycles * repetition_hz)) <= MAX_SIGNAL_DISAGREEMENT_CENTS


def normalized_peak(centered, fs, target):
    """Select the shortest well-supported period by autocorrelation and spectrum."""
    n = len(centered)
    lo = math.ceil(fs / MAX_HZ)
    hi = min(math.floor(fs / MIN_HZ), n // 2)
    lags = np.arange(lo, hi + 1)
    if len(lags) < 3:
        return None, None, None, []
    prefix = np.r_[0., np.cumsum(centered**2)]
    numer = signal.fftconvolve(centered, centered[::-1], mode='full')[n - 1 + lags]
    denom = np.sqrt(np.maximum(0., prefix[n - lags] * (prefix[n] - prefix[lags])))
    correlation = np.clip(np.divide(numer, denom, where=denom > 0.,
                                    out=np.zeros_like(numer)), -1., 1.)
    ratio = 2.**(TARGET_TOLERANCE_CENTS / 1200.)
    target_lag = (lags >= fs / (target * ratio)) & (lags <= fs * ratio / target)
    target_correlation = float(np.max(correlation[target_lag])) if target_lag.any() else None
    peaks, _ = signal.find_peaks(correlation)
    if not len(peaks):
        return None, None, target_correlation, []
    threshold = max(PERIODICITY_MIN, float(np.max(correlation[peaks])) - NEAR_MAX_CORRELATION)
    candidates = [(float(fs / (lags[i] + peak_offset(correlation, i))), float(correlation[i]))
                  for i in peaks if correlation[i] >= threshold]
    if not candidates:
        return None, None, target_correlation, []

    weighted = centered * np.hanning(n)
    time = np.arange(n) / fs
    rejected = []
    confirmed_subharmonics = []
    for i, (frequency, score) in enumerate(candidates):
        # Every previously confirmed component must complete a whole number
        # of cycles in this candidate's period.
        if any(not has_whole_cycles(component, frequency) for component in confirmed_subharmonics):
            continue
        divides = [longer for longer, repeat_score in candidates[i + 1:]
                   if repeat_score >= score and has_whole_cycles(frequency, longer)]
        if not divides:
            return frequency, score, target_correlation, rejected
        amplitude = spectral_amplitude(weighted, time, frequency)
        enough_energy = max(1e-12, amplitude * SUBHARMONIC_MIN_RATIO)
        evidence = [longer for longer in divides
                    if spectral_amplitude(weighted, time, longer) > enough_energy]
        if not evidence:
            return frequency, score, target_correlation, rejected
        confirmed_subharmonics.extend(evidence)
        rejected.extend(dict(frequency_hz=frequency, subharmonic_hz=longer) for longer in evidence)
    return None, None, target_correlation, rejected


def dominant_peak(centered, fs):
    """Return the strongest spectral component, which can be a harmonic."""
    n = len(centered)
    nfft = 1 << (4 * n - 1).bit_length()
    magnitudes = abs(np.fft.rfft(centered * np.hanning(n), nfft))
    lo = math.ceil(MIN_HZ * nfft / fs)
    hi = min(math.floor(6000. * nfft / fs), len(magnitudes) - 2)
    if hi <= lo:
        return None
    peak = np.argmax(magnitudes[lo:hi + 1]) + lo
    offset = peak_offset(magnitudes, peak)
    return float((peak + offset) * fs / nfft)


def describe_window(wave, fs, target, include_spectrum=False):
    centered = np.asarray(wave, dtype=np.float64) - float(np.mean(wave))
    rms = float(np.sqrt(np.mean(centered**2)))
    if rms < 1e-12:
        return dict(rms_pa=rms, fundamental_hz=None, periodicity=None, target_periodicity=None,
                    dominant_peak_hz=None, rejected_subharmonics=[])
    frequency, score, target_score, rejected = normalized_peak(centered, fs, target)
    return dict(rms_pa=rms, fundamental_hz=frequency, periodicity=score,
                target_periodicity=target_score,
                dominant_peak_hz=dominant_peak(centered, fs) if include_spectrum else None,
                rejected_subharmonics=rejected)


def classify_trial(trial, trace, wave, fs):
    """Classify the two sustained windows using cup pressure and bell radiation."""
    target = trial['target_hz']
    windows = {}
    for name, bounds in (('early', trial['previous_window_s']),
                         ('late', trial['comparison_window_s'])):
        start, stop = (round(t * fs) for t in bounds)
        if stop - start < fs / MIN_HZ or start < 0 or stop > min(len(trace), len(wave)):
            raise ValueError('Sustained windows are outside the recorded waveforms or too short.')
        windows[name] = {
            'cup': describe_window(trace[start:stop, 0], fs, target),
            'radiation': describe_window(wave[start:stop], fs, target, include_spectrum=True),
        }
    early_cup, late_cup = (windows[key]['cup'] for key in ('early', 'late'))
    early_sound, late_sound = (windows[key]['radiation'] for key in ('early', 'late'))
    early, late = early_sound['fundamental_hz'], late_sound['fundamental_hz']
    change = cents(late, early) if early and late else None
    pitch_error = cents(late, target) if late else None
    agreement = (abs(cents(cup['fundamental_hz'], radiation['fundamental_hz']))
                 if cup['fundamental_hz'] and radiation['fundamental_hz'] else None
                 for cup, radiation in ((early_cup, early_sound), (late_cup, late_sound)))
    disagreement = any(value is None or value > MAX_SIGNAL_DISAGREEMENT_CENTS for value in agreement)
    if (late_cup['rms_pa'] < CUP_RMS_MIN_PA
            or (early_cup['rms_pa'] < CUP_RMS_MIN_PA and late_cup['rms_pa'] <= 2. * CUP_RMS_MIN_PA)
            or late_sound['rms_pa'] < REFERENCE_PA):
        outcome = 'no_sustain'
    elif (disagreement or change is None or abs(change) > MAX_WINDOW_CHANGE_CENTS
          or late_cup['rms_pa'] < .65 * early_cup['rms_pa']
          or late_sound['rms_pa'] < .65 * early_sound['rms_pa']):
        outcome = 'unstable'
    elif max(abs(cents(early, target)), abs(pitch_error)) <= TARGET_TOLERANCE_CENTS:
        outcome = 'target'
    else:
        outcome = 'other'
    return dict(outcome=outcome, fundamental_hz=late, early_fundamental_hz=early,
                pitch_error_cents=pitch_error, frequency_change_cents=change,
                sustained_windows=windows)
