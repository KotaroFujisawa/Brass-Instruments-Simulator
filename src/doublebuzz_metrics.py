"""波形から、目標音の周期倍化と二周波成分を判別する。"""

import math

from lip_shift_sweep_metrics import cents, peak_offset
from trumpet import np, signal


CUP_RMS_MIN_PA = 40.0
RADIATION_RMS_MIN_PA = 20e-6
TARGET_TOLERANCE_CENTS = 75.0
MATCH_TOLERANCE_CENTS = 30.0
HALF_AMPLITUDE_MIN = 0.12
SECOND_AMPLITUDE_MIN = 0.20


def _spectral_peaks(samples, fs):
    length = len(samples)
    transform_size = 1 << (4 * length - 1).bit_length()
    window = np.hanning(length)
    spectrum = np.abs(np.fft.rfft(samples * window, n=transform_size))
    spectrum *= 2.0 / window.sum()
    peak_indices, _ = signal.find_peaks(spectrum, height=0.025 * spectrum.max())
    peaks = [
        (float((index + peak_offset(spectrum, int(index))) * fs / transform_size),
         float(spectrum[index]))
        for index in peak_indices
    ]
    return sorted(peaks, key=lambda peak: peak[1], reverse=True)


def _near_peak(peaks, estimate_hz, tolerance_hz):
    return next((peak for peak in peaks if abs(peak[0] - estimate_hz) <= tolerance_hz), None)


def _period_correlation(samples, lag):
    whole = int(lag)
    fraction = lag - whole
    if whole < 1 or whole >= len(samples) // 3:
        return 0.0
    first = samples[:-whole - 1]
    second = (1.0 - fraction) * samples[whole:-1] + fraction * samples[whole + 1:]
    numerator = np.einsum("i,i->", first, second)
    denominator = np.sqrt(np.einsum("i,i->", first, first) * np.einsum("i,i->", second, second))
    return float(numerator / denominator) if denominator > 0.0 else 0.0


def _harmonically_related(first_hz, second_hz, resolution_hz):
    # Harmonics that share a short repeating cycle are not two independent tones.
    low, high = sorted((first_hz, second_hz))
    for denominator in range(1, 6):
        numerator = round(high * denominator / low)
        if numerator <= 8:
            expected = low * numerator / denominator
            if abs(high - expected) <= max(0.45 * resolution_hz, 0.009 * expected):
                return True
    return False


def _measure(samples, fs, target_hz, rms_threshold):
    measurement = {
        "classification": "no_sustain",
        "carrier_hz": None,
        "subharmonic_hz": None,
        "half_to_carrier": None,
        "r_at_1t": None,
        "r_at_2t": None,
        "rms_pa": 0.0,
        "dominant_peak_hz": None,
        "two_tone_hz": None,
    }
    if len(samples) == 0:
        return measurement
    if not np.isfinite(samples).all():
        measurement["classification"] = "invalid"
        return measurement
    centered = samples - samples.mean()
    measurement["rms_pa"] = float(np.sqrt(np.mean(centered**2)))
    if measurement["rms_pa"] < rms_threshold:
        return measurement
    if len(centered) * target_hz / fs < 12:
        measurement["classification"] = "irregular"
        return measurement
    resolution = fs / len(centered)
    peaks = _spectral_peaks(centered, fs)
    peaks = [peak for peak in peaks if peak[0] >= max(3.0 * resolution, 0.1 * target_hz)]
    if not peaks:
        measurement["classification"] = "irregular"
        return measurement

    dominant_hz, dominant_strength = peaks[0]
    measurement["dominant_peak_hz"] = dominant_hz
    target_peaks = [
        peak for peak in peaks
        if abs(cents(peak[0], target_hz)) <= TARGET_TOLERANCE_CENTS
        and peak[1] >= max(0.14 * dominant_strength, 0.25 * measurement["rms_pa"])
    ]
    if target_peaks:
        carrier_hz, carrier_strength = target_peaks[0]
        half_peak = _near_peak(peaks, carrier_hz / 2.0, max(0.45 * resolution, 0.012 * carrier_hz / 2.0))
        r_at_1t = _period_correlation(centered, fs / carrier_hz)
        r_at_2t = _period_correlation(centered, 2.0 * fs / carrier_hz)
        measurement.update(carrier_hz=carrier_hz, r_at_1t=r_at_1t, r_at_2t=r_at_2t)
        if half_peak is not None:
            half_hz, half_strength = half_peak
            ratio = half_strength / carrier_strength
            measurement.update(subharmonic_hz=half_hz, half_to_carrier=ratio)
            # With a dominant octave-lower fundamental, the carrier may simply be
            # its second harmonic. Require a comparable or stronger carrier.
            period_doubled = HALF_AMPLITUDE_MIN <= ratio <= 1.0 and r_at_2t >= 0.93
            if period_doubled and r_at_2t - r_at_1t >= 0.025:
                measurement["classification"] = "period_doubling"
                return measurement

        for second_hz, second_strength in peaks:
            if second_strength < max(SECOND_AMPLITUDE_MIN * carrier_strength, 0.20 * measurement["rms_pa"]):
                break
            separated = abs(second_hz - carrier_hz) >= max(2.5 * resolution, 0.04 * carrier_hz)
            if separated and not _harmonically_related(carrier_hz, second_hz, resolution):
                measurement.update(classification="two_tones", two_tone_hz=second_hz)
                return measurement
        if r_at_1t >= 0.92:
            measurement["classification"] = "ordinary_target"
            return measurement

    measurement["classification"] = "irregular"
    # A strong harmonic of another note can be the largest peak, so also
    # consider the period implied by nearby submultiples of the dominant peak.
    for divisor in range(1, 5):
        if _period_correlation(centered, divisor * fs / dominant_hz) >= 0.92:
            measurement["classification"] = "other"
            break
    return measurement


def _matches(early, late, field):
    first = early[field]
    second = late[field]
    return (
        first is not None
        and second is not None
        and abs(cents(first, second)) <= MATCH_TOLERANCE_CENTS
    )


def _compatible(first, second, state):
    if first["classification"] != state or second["classification"] != state:
        return False
    if state in ("period_doubling", "two_tones", "ordinary_target"):
        if not _matches(first, second, "carrier_hz"):
            return False
    if state == "period_doubling":
        return _matches(first, second, "subharmonic_hz")
    if state == "two_tones":
        return _matches(first, second, "two_tone_hz")
    if state == "other":
        return _matches(first, second, "dominant_peak_hz")
    return True


def _signal_result(measurements, include_onset):
    early = measurements["early"]
    late = measurements["late"]
    state = late["classification"]
    if state in ("invalid", "no_sustain"):
        return state
    if _compatible(early, late, state):
        if include_onset and state not in ("period_doubling", "two_tones"):
            if any(
                measurements[name]["classification"] in ("period_doubling", "two_tones")
                for name in ("attack", "onset") if name in measurements
            ):
                return "transient"
        return state
    return "transient"


def diagnose_doublebuzz(cup, radiation, fs, target_hz, windows=None, *, include_onset=True):
    """Classify repeated cycles in two separate sustained pressure windows.

    Two (start, stop) windows in seconds can override the two final 0.12 s
    windows. When radiation is supplied a stable result requires agreement
    between cup and radiation. A two-frequency result describes the waveform
    and does not identify a lip-motion mechanism.
    """
    if not math.isfinite(fs) or not math.isfinite(target_hz) or not (0.0 < target_hz < fs / 2.0):
        raise ValueError("Require a positive target frequency below the Nyquist frequency.")
    traces = {"cup": np.asarray(cup, dtype=np.float64)}
    thresholds = {"cup": CUP_RMS_MIN_PA, "radiation": RADIATION_RMS_MIN_PA}
    if radiation is not None:
        traces["radiation"] = np.asarray(radiation, dtype=np.float64)
    if any(trace.ndim != 1 for trace in traces.values()):
        raise ValueError("Each pressure signal must have one dimension.")
    common_length = min(len(trace) for trace in traces.values())
    duration = common_length / fs
    if windows is None:
        end = duration - min(0.010, 0.05 * duration)
        width = min(0.120, end / 3.0)
        windows = ((end - 2.0 * width, end - width), (end - width, end))
    else:
        early, late = windows
        if not (0.0 <= early[0] < early[1] <= late[0] < late[1] <= duration + 0.5 / fs):
            raise ValueError("Two nonoverlapping, ordered windows must fit inside the signal.")
    intervals = {"early": tuple(windows[0]), "late": tuple(windows[1])}
    if include_onset and windows[0][0] > 0.0:
        first_width = windows[0][1] - windows[0][0]
        onset_start = max(0.0, windows[0][0] - first_width)
        if onset_start > 0.0:
            attack_start = min(0.025, 0.25 * onset_start)
            intervals["attack"] = (attack_start, min(windows[0][0], attack_start + first_width))
        intervals["onset"] = (onset_start, windows[0][0])

    derived = {}
    for name, (start, stop) in intervals.items():
        interval = slice(round(start * fs), min(common_length, round(stop * fs)))
        derived[name] = {
            channel: _measure(trace[interval], fs, target_hz, thresholds[channel])
            for channel, trace in traces.items()
        }
    channel_states = {
        channel: _signal_result({name: derived[name][channel] for name in derived}, include_onset)
        for channel in traces
    }
    state = channel_states["cup"]
    if radiation is not None:
        radiation_state = channel_states["radiation"]
        if "invalid" in (state, radiation_state):
            state = "invalid"
        elif "no_sustain" in (state, radiation_state):
            state = "no_sustain"
        elif not (
            state == radiation_state
            and all(_compatible(derived[name]["cup"], derived[name]["radiation"], state)
                    for name in ("early", "late"))
        ):
            state = "transient" if "transient" in channel_states.values() else "irregular"
    return {
        "classification": state,
        "channel_classifications": channel_states,
        "window_times_s": intervals,
        "windows": derived,
    }
