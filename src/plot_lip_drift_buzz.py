"""Compare controlled lip settings and the radiated pitch in three brass models."""

import argparse
import json
from pathlib import Path

from plot_lip_shift import GRID, INK, MUTED, np, plt, save, style
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.ticker import MaxNLocator, MultipleLocator


INSTRUMENTS = {
    'trumpet': ('トランペット B♭4', 466.1637615180899),
    'trombone': ('トロンボーン B♭3', 233.08188075904496),
    'tuba': ('BB♭チューバ B♭2', 116.54094037952248),
}
MODES = {
    'fixed': ('設定を維持', '#60768B', (0, (2, 2))),
    'lower_only': ('下唇だけ変える', '#087B70', '-'),
    'common': ('上下を同じ割合で変える', '#A7552F', (0, (5, 2.5))),
}
RAMP = '#F3F6F8'
PLATEAU = '#E9F1F3'


def profile_points(case):
    profile = case.get('profile', [])
    if len(profile) and isinstance(profile[0], dict):
        profile = [[row['time_s'], row['upper_hz'], row['lower_hz']] for row in profile]
    return np.asarray(profile, dtype=float).reshape(-1, 3)


def draw_settings(axis, group):
    values = []
    for mode, (_, color, linestyle) in MODES.items():
        profile = profile_points(group.get(mode, {}))
        if not len(profile):
            continue
        time, upper, lower = profile.T
        if mode != 'lower_only' or not len(profile_points(group.get('fixed', {}))):
            axis.step(time, upper, where='post', color=color, linestyle=linestyle,
                      lw=1.6, label=mode)
        axis.step(time, lower, where='post', color=color, linestyle=linestyle, lw=1.6)
        values.extend((upper, lower))
    if not values:
        axis.text(.5, .52, '設定データなし', transform=axis.transAxes, ha='center', color=MUTED)
        return
    ordered = np.concatenate(values)
    lo, hi = float(ordered.min()), float(ordered.max())
    padding = max(2.0, .09 * (hi - lo))
    axis.set_ylim(lo - padding, hi + padding)


def draw_radiation(axis, group, target):
    observed = [target]
    for mode, (_, color, linestyle) in MODES.items():
        track = group.get(mode, {}).get('track', [])
        if not track:
            continue
        time = np.array([row['time_s'] for row in track])
        primary = np.full(len(time), np.nan)
        secondary = primary.copy()
        accepted_time = []
        off_target_time = []
        for index, row in enumerate(track):
            if row['split'] and row['main'] is not None and row['secondary'] is not None:
                primary[index] = row['main'][0]
                secondary[index] = row['secondary'][0]
                accepted_time.append(index)
            elif row.get('off_target_pair'):
                primary[index] = row['off_target_pair']['main'][0]
                secondary[index] = row['off_target_pair']['secondary'][0]
                off_target_time.append(index)
            elif row['ordinary_frequency_hz'] is not None:
                primary[index] = row['ordinary_frequency_hz']
        axis.plot(time, primary, color=color, linestyle=linestyle, lw=1.7)
        axis.plot(time, secondary, color=color, linestyle=linestyle, lw=1.55)
        if accepted_time:
            marks = np.array(accepted_time[::3])
            for frequency in (primary, secondary):
                axis.scatter(time[marks], frequency[marks], s=15, facecolor='white',
                             edgecolor=color, linewidth=.8, zorder=4)
        if off_target_time:
            marks = np.array(off_target_time[::3])
            for frequency in (primary, secondary):
                axis.scatter(time[marks], frequency[marks], s=15, marker='s', facecolor='white',
                             edgecolor=color, linewidth=.8, zorder=4)
        observed.extend(primary[np.isfinite(primary)])
        observed.extend(secondary[np.isfinite(secondary)])
    axis.axhline(target, color='#9AA9B9', ls=':', lw=1.1, zorder=0)
    if len(observed) == 1:
        axis.text(.5, .51, '判定できた周波数なし', transform=axis.transAxes,
                  ha='center', color=MUTED)
    low, high = min(observed), max(observed)
    pad = max(.07 * target, .09 * (high - low))
    axis.set_ylim(max(0., low - pad), high + pad)


def draw_instrument(settings, sound, instrument, group):
    title, target = INSTRUMENTS[instrument]
    sample = next((entry for entry in group.values() if 'case' in entry), {})
    case = sample.get('case', {})
    pressure = case.get('pressure_kpa')
    suffix = f'　{pressure:.3g} kPa' if pressure is not None else ''
    settings.set_title(title + suffix, loc='left', pad=8, fontsize=12, weight='bold')
    draw_settings(settings, group)
    draw_radiation(sound, group, target)
    duration = case.get('seconds', 2.52)
    timing = case.get('change_times_s', ())
    for axis in (settings, sound):
        if len(timing) == 4:
            first, down, up, last = timing
            axis.axvspan(first, down, color=RAMP, zorder=-2)
            axis.axvspan(down, up, color=PLATEAU, zorder=-2)
            axis.axvspan(up, last, color=RAMP, zorder=-2)
        axis.set_xlim(0., duration)
        axis.set_axisbelow(True)
        axis.grid(color=GRID, linewidth=.65)
        axis.yaxis.set_major_locator(MaxNLocator(nbins=5))
        axis.xaxis.set_major_locator(MultipleLocator(.5))
        axis.tick_params(labelsize=9, length=3)
    unavailable = [label for key, (label, _, _) in MODES.items()
                   if group.get(key, {}).get('error')]
    if unavailable:
        settings.text(.98, .06, '計算不能　' + '、'.join(unavailable), fontsize=8.4,
                      ha='right', transform=settings.transAxes, color=MUTED)


def draw(payload, output):
    fig, axes = plt.subplots(2, 3, sharex='col', figsize=(13.2, 6.65))
    fig.subplots_adjust(left=.086, right=.979, top=.745, bottom=.153, hspace=.23, wspace=.26)
    fig.text(.079, .95, '唇の固有振動数をずらしたときの放射音', fontsize=22,
             va='top', weight='bold', color=INK)
    fig.text(.079, .879, '各楽器の吹奏圧を一定に保ち、下唇だけを変えた場合と、上下を同じ割合で変えた場合を比較。',
             fontsize=10.4, color=MUTED, va='top')
    handles = [Line2D([], [], color=color, ls=linestyle, lw=1.8, label=label)
               for label, color, linestyle in MODES.values()]
    handles.extend((
        Patch(fc=PLATEAU, ec='none', label='変更後の設定を保持'),
        Line2D([], [], color=INK, marker='o', markerfacecolor='white', markersize=4.1,
               lw=0., label='目標付近の二周波'),
    ))
    fig.legend(handles=handles, loc='upper left', bbox_to_anchor=(.071, .84), ncol=len(handles),
               frameon=False, fontsize=9.2, columnspacing=1.4, handletextpad=.55)
    for column, instrument in enumerate(INSTRUMENTS):
        group = {mode: payload.get(f'{instrument}_{mode}', {}) for mode in MODES}
        draw_instrument(axes[0, column], axes[1, column], instrument, group)
    axes[0, 0].set_ylabel('唇の固有振動数（Hz）')
    axes[1, 0].set_ylabel('放射音の周波数（Hz）')
    fig.supxlabel('計算開始からの時間（秒）', y=.088, fontsize=11)
    fig.text(.079, .034, '下段の横点線は目標音。四角は目標音程から外れた二周波。空白は周波数の判定外。',
             color=MUTED, fontsize=9.15)
    save(fig, output / 'lip_drift_comparison')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path)
    args = parser.parse_args()
    payload = json.loads(args.input.read_bytes())
    payload = payload.get('cases', payload)
    if not any(f'{instrument}_{mode}' in payload for instrument in INSTRUMENTS for mode in MODES):
        parser.error('The input does not contain summarized drift cases.')
    output = args.output_dir or args.input.parent
    output.mkdir(parents=True, exist_ok=True)
    style()
    draw(payload, output)


if __name__ == '__main__':
    main()
