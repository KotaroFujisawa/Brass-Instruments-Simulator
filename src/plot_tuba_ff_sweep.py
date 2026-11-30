"""Plot the nonlinear pedal B-flat pressure sweep for two lower-lip modes."""
import argparse
import json
import math
from pathlib import Path

from plot_lip_shift import GRID, INK, MODES, MUTED, OUTCOMES, plt, save, style, read_json
from matplotlib.lines import Line2D
from matplotlib.ticker import MaxNLocator, MultipleLocator, StrMethodFormatter


COMPARED_MODES = ('free', 'rim')
MISSING = 'missing'
POINT_STYLES = {
    'target': ('持続したB♭1', OUTCOMES['target'][1], 's'),
    'other': ('別の音程で持続', OUTCOMES['other'][1], 'D'),
    'unstable': ('発振が不安定', OUTCOMES['unstable'][1], '^'),
    'no_sustain': ('持続発振なし', '#A8BAC9', 'v'),
    'invalid': ('数値判定不能', OUTCOMES['invalid'][1], 'x'),
    MISSING: ('未計算', '#94A3B3', 'o'),
}
LIMIT_STYLES = {
    'sample_limit': ('上端のグリッド点で成功', '^'),
    'complete_above': ('より高い調査点はB♭1の判定外', 'o'),
    'unresolved_above': ('それより高い点に未計算・判定不能', 's'),
}


def coordinates(row):
    return round(float(row['lip_frequency_hz']), 9), round(float(row['blowing_pressure_pa']) / 1000, 9)


def prepare_grid(payload):
    frequencies = {round(float(f), 9) for f in payload['lip_frequencies_hz']}
    pressures = {round(float(p), 9) for p in payload['pressures_kpa']}
    rows = {mode: {} for mode in COMPARED_MODES}
    for row in payload['trials']:
        mode = row['lower_lip_mode']
        if mode not in rows:
            raise ValueError(f'Unexpected lower-lip mode: {mode}')
        status = row['outcome']
        if status not in OUTCOMES:
            raise ValueError(f'Unexpected trial outcome: {status}')
        x, y = coordinates(row)
        rows[mode][(x, y)] = status
        frequencies.add(x)
        pressures.add(y)
    for error in payload.get('errors', ()):
        mode = error['lower_lip_mode']
        if mode in rows:
            x, y = coordinates(error)
            rows[mode].setdefault((x, y), 'invalid')
            frequencies.add(x)
            pressures.add(y)
    if not frequencies or not pressures or any(
            not math.isfinite(value) or value <= 0 for value in frequencies | pressures):
        raise ValueError('The sweep needs positive finite pressure and frequency coordinates.')
    target_hz = float(payload.get('target_hz') or payload.get('note', {}).get('target_hz') or
                      440 * 2**((34 - 69) / 12))
    return sorted(frequencies), sorted(pressures), rows, target_hz


def success_bands(frequencies, statuses, pressure):
    bands = []
    active = []
    for frequency in frequencies:
        if statuses.get((frequency, pressure)) == 'target':
            active.append(frequency)
        elif active:
            bands.append(active)
            active = []
    if active:
        bands.append(active)
    return [
        dict(lo_hz=band[0], hi_hz=band[-1], width_hz=round(band[-1] - band[0], 9), points=len(band))
        for band in bands
    ]


def summarize(frequencies, pressures, rows, target_hz):
    result = dict(target_hz=target_hz, lip_frequencies_hz=frequencies, pressures_kpa=pressures, modes={})
    upper = pressures[-1]
    for mode, statuses in rows.items():
        by_pressure = []
        for pressure in pressures:
            outcomes = [statuses.get((frequency, pressure), MISSING) for frequency in frequencies]
            bands = success_bands(frequencies, statuses, pressure)
            by_pressure.append(dict(
                pressure_kpa=pressure, success_count=outcomes.count('target'),
                missing_count=outcomes.count(MISSING), invalid_count=outcomes.count('invalid'),
                bands=bands, longest_width_hz=max((band['width_hz'] for band in bands), default=None),
            ))
        by_frequency = []
        for frequency in frequencies:
            successes = [p for p in pressures if statuses.get((frequency, p)) == 'target']
            highest = max(successes, default=None)
            if highest is None:
                status = 'no_observed_target'
                unresolved = [p for p in pressures if statuses.get((frequency, p), MISSING) in (MISSING, 'invalid')]
                next_failure = None
            else:
                above = [p for p in pressures if p > highest]
                unresolved = [p for p in above if statuses.get((frequency, p), MISSING) in (MISSING, 'invalid')]
                next_failure = next((p for p in above if statuses.get((frequency, p), MISSING)
                                     not in (MISSING, 'invalid', 'target')), None)
                status = ('sample_limit' if highest == upper else
                          'unresolved_above' if unresolved else 'complete_above')
            by_frequency.append(dict(
                lip_frequency_hz=frequency, highest_target_pressure_kpa=highest,
                next_valid_non_target_pressure_kpa=next_failure, unresolved_higher_pressures_kpa=unresolved,
                status=status,
            ))
        best = max((band['highest_target_pressure_kpa'] for band in by_frequency
                    if band['highest_target_pressure_kpa'] is not None), default=None)
        result['modes'][mode] = dict(
            by_pressure=by_pressure, by_frequency=by_frequency, highest_target_pressure_kpa=best,
            reaches_pressure_limit=best == upper, target_count=sum(row['success_count'] for row in by_pressure),
            invalid_count=sum(row['invalid_count'] for row in by_pressure),
            missing_count=sum(row['missing_count'] for row in by_pressure),
        )
    return result


def frame(axes, frequencies, pressures, target_hz, *, label_frequency=True):
    span = max(frequencies[-1] - frequencies[0], 4.)
    margin = .045 * span
    step = min((b - a for a, b in zip(pressures, pressures[1:])), default=.5)
    for axis in axes:
        if label_frequency:
            axis.set_xlim(frequencies[0] - margin, frequencies[-1] + margin)
            axis.xaxis.set_major_locator(MaxNLocator(9, steps=[1, 2, 2.5, 5, 10]))
            if frequencies[0] <= target_hz <= frequencies[-1]:
                axis.axvline(target_hz, color=INK, linewidth=.9, dashes=(3, 2), zorder=2)
        axis.set_ylim(pressures[0] - .36 * step, pressures[-1] + .36 * step)
        axis.yaxis.set_major_locator(MultipleLocator(.5))
        axis.xaxis.set_major_formatter(StrMethodFormatter('{x:g}'))
        axis.yaxis.set_major_formatter(StrMethodFormatter('{x:g}'))
        axis.set_axisbelow(True)
        axis.grid(color=GRID, linewidth=.65)
        axis.tick_params(labelsize=9, length=3)


def draw_map(frequencies, pressures, rows, target_hz, output, pitch_tolerance_cents):
    fig, axes = plt.subplots(1, 2, figsize=(12.6, 6.0), sharex=True, sharey=True)
    fig.subplots_adjust(left=.085, right=.971, top=.738, bottom=.17, wspace=.15)
    fig.text(.085, .942, 'B♭チューバのペダルB♭1  下唇の拘束と発音範囲',
             fontsize=21, weight='bold', va='top')
    fig.text(.085, .866,
             f'軸対称の非線形計算。目標音は{target_hz:.2f} Hz、判定範囲は±{pitch_tolerance_cents:g}セント。',
             fontsize=10.8, color=MUTED, va='top')
    used = set()
    for axis, (mode, statuses) in zip(axes, rows.items()):
        points = {category: [] for category in POINT_STYLES}
        for pressure in pressures:
            for frequency in frequencies:
                points[statuses.get((frequency, pressure), MISSING)].append((frequency, pressure))
        for status, samples in points.items():
            if not samples:
                continue
            used.add(status)
            _, color, mark = POINT_STYLES[status]
            x, y = zip(*samples)
            if status == MISSING:
                axis.scatter(x, y, marker=mark, s=21, facecolors='none', edgecolors=color,
                             linewidths=.9, zorder=3)
            else:
                axis.scatter(x, y, marker=mark, s=42, color=color, linewidths=1.1, zorder=4)
        axis.set_title(MODES[mode][0], fontsize=12.5, weight='bold', loc='left', pad=8)
    frame(axes, frequencies, pressures, target_hz)
    keys = [
        Line2D([], [], marker=marker, color=color, markerfacecolor='none' if status == MISSING else color,
               markersize=5.7, linestyle='none', label=label)
        for status, (label, color, marker) in POINT_STYLES.items() if status in used
    ]
    fig.legend(handles=keys, loc='upper left', bbox_to_anchor=(.078, .834), ncol=len(keys), frameon=False,
               fontsize=9.4, columnspacing=1.3, handletextpad=.46)
    fig.supxlabel('上唇の固有振動数（Hz）', y=.083, fontsize=12)
    fig.supylabel('定常吹奏圧（kPa）', x=.014, fontsize=12)
    fig.text(.085, .031, '1マーカーは1試行。破線は目標音の周波数。隣接点の間は補間していません。',
             fontsize=9.5, color=MUTED)
    save(fig, output / 'bb1_nonlinear_playability')


def draw_limits(summary, output):
    frequencies, pressures = summary['lip_frequencies_hz'], summary['pressures_kpa']
    target_hz = summary['target_hz']
    fig, (limits, bands) = plt.subplots(1, 2, figsize=(13.0, 6.1), sharey=True)
    fig.subplots_adjust(left=.081, right=.973, top=.655, bottom=.168, wspace=.22)
    fig.text(.081, .944, 'ペダルB♭1を保てた吹奏圧と唇の設定幅',
             fontsize=21, weight='bold', va='top')
    refinement = ' 左図は追加の圧力点も反映。' if summary.get('pressure_refinement') else ''
    fig.text(.081, .867,
             f'今回調べた範囲は{pressures[0]:g}〜{pressures[-1]:g} kPa。各点は離散的な条件での確認結果。'
             + refinement, fontsize=10.8, color=MUTED, va='top')
    limits.set_title('上唇の固有振動数ごとの最高成功圧', loc='left', fontsize=12.5, weight='bold', pad=8)
    bands.set_title('吹奏圧ごとの最も広い連続成功帯', loc='left', fontsize=12.5, weight='bold', pad=8)
    frame([limits], frequencies, pressures, target_hz)
    frame([bands], frequencies, pressures, target_hz, label_frequency=False)
    limits.set_xlabel('上唇の固有振動数（Hz）')
    bands.set_xlabel('連続する成功点の端から端までの幅（Hz）')
    fig.supylabel('定常吹奏圧（kPa）', x=.013, fontsize=12)

    seen_limits = set()
    greatest_width = 0.
    for mode, data in summary['modes'].items():
        label, color = MODES[mode]
        for row in data['by_frequency']:
            highest = row['highest_target_pressure_kpa']
            if highest is None:
                continue
            status = row['status']
            seen_limits.add(status)
            _, symbol = LIMIT_STYLES[status]
            limits.scatter(row['lip_frequency_hz'], highest, s=106 if mode == 'free' else 38,
                           marker=symbol, facecolors='none' if mode == 'free' else color,
                           edgecolors=color, linewidths=1.45, zorder=4 if mode == 'free' else 5)
        for row in data['by_pressure']:
            width = row['longest_width_hz']
            if width is None:
                continue
            greatest_width = max(greatest_width, width)
            unresolved = row['missing_count'] or row['invalid_count']
            bands.scatter(width, row['pressure_kpa'], s=97 if mode == 'free' else 30,
                          marker='s' if unresolved else 'o', facecolors='none' if mode == 'free' else color,
                          edgecolors=color, linewidths=1.4, zorder=4 if mode == 'free' else 5)

    bands.set_xlim(-.055 * max(4, greatest_width), 1.14 * max(4, greatest_width))
    bands.xaxis.set_major_locator(MaxNLocator(7, steps=[1, 2, 2.5, 5, 10]))
    mode_keys = [
        Line2D([], [], color=MODES[mode][1], marker='o', linestyle='none', markersize=7.5,
               markerfacecolor='none' if mode == 'free' else MODES[mode][1], label=MODES[mode][0])
        for mode in COMPARED_MODES
    ]
    status_keys = [
        Line2D([], [], color=MUTED, marker=marker, linestyle='none', markersize=6.4, label=label)
        for key, (label, marker) in LIMIT_STYLES.items() if key in seen_limits
    ]
    fig.legend(handles=mode_keys, loc='upper left', bbox_to_anchor=(.074, .832), ncol=len(mode_keys),
               frameon=False, fontsize=9.6, handletextpad=.45)
    if status_keys:
        fig.legend(handles=status_keys, loc='upper left', bbox_to_anchor=(.074, .781),
                   ncol=len(status_keys), frameon=False, fontsize=9.2, handletextpad=.45)
    fig.text(.081, .061,
             '左図の上向き三角は掃引の上端で成功した点。右図の四角は、その圧力の一部に未計算・判定不能がある条件。',
             fontsize=9.2, color=MUTED)
    fig.text(.081, .029,
             '成功点がない条件は空欄。連続成功帯は未計算・判定不能の点をまたがず、最高成功圧は物理的な限界を示しません。',
             fontsize=9.2, color=MUTED)
    save(fig, output / 'bb1_nonlinear_pressure_limit')


def add_pressure_refinement(summary, regular, refinement):
    """Use focused measurements for pressure maxima without changing regular-grid widths."""
    fields = ('note', 'rim_lip_parameters', 'duration_s', 'sample_rate_hz', 'lower_fixed_hz')
    if any(regular.get(field) != refinement.get(field) for field in fields):
        raise ValueError('Pressure refinement uses different model settings.')
    frequencies, pressures, rows, target = prepare_grid(regular)
    fine_frequencies, fine_pressures, extra, _ = prepare_grid(refinement)
    if not set(fine_frequencies) <= set(frequencies):
        raise ValueError('Refined pressure trials must reuse regular lip frequencies.')
    if not all(pressures[0] <= p <= pressures[-1] for p in fine_pressures):
        raise ValueError('Refined pressure points must be inside the regular pressure range.')
    combined = {mode: rows[mode] | extra[mode] for mode in rows}
    full_pressures = sorted(set(pressures) | set(fine_pressures))
    refined = summarize(frequencies, full_pressures, combined, target)
    for mode, data in summary['modes'].items():
        table = {entry['lip_frequency_hz']: entry for entry in refined['modes'][mode]['by_frequency']}
        used = {f for f, _ in extra[mode]}
        data['by_frequency'] = [table[row['lip_frequency_hz']] if row['lip_frequency_hz'] in used else row
                                for row in data['by_frequency']]
        best = max((row['highest_target_pressure_kpa'] for row in data['by_frequency']
                    if row['highest_target_pressure_kpa'] is not None), default=None)
        data['highest_target_pressure_kpa'] = best
        data['reaches_pressure_limit'] = best == pressures[-1]
    summary['pressure_refinement'] = dict(lip_frequencies_hz=fine_frequencies, pressures_kpa=fine_pressures)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('--output-dir', type=Path)
    parser.add_argument('--refinement', type=Path, help='Additional pressure trials at regular lip frequencies.')
    args = parser.parse_args()
    payload = read_json(args.input)
    output = args.output_dir or args.input.parent
    output.mkdir(parents=True, exist_ok=True)
    style()
    frequencies, pressures, rows, target = prepare_grid(payload)
    tolerance = float(payload.get('pitch_tolerance_cents', 75))
    summary = summarize(frequencies, pressures, rows, target)
    summary['pitch_tolerance_cents'] = tolerance
    if args.refinement:
        add_pressure_refinement(summary, payload, read_json(args.refinement))
    draw_map(frequencies, pressures, rows, target, output, tolerance)
    draw_limits(summary, output)
    (output / 'bb1_nonlinear_summary.json').write_text(
        json.dumps(summary, indent=2, ensure_ascii=False, allow_nan=False) + '\n', encoding='utf-8',
    )


if __name__ == '__main__':
    main()
