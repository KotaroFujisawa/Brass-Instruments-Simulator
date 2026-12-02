"""Draw comparable high-G playability maps and adjacent-note tolerance widths."""

import argparse
from pathlib import Path

from plot_lip_shift import GRID, INK, MUTED, OUTCOMES, edges, np, plt, save, style, read_json

from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.ticker import MultipleLocator, StrMethodFormatter


G_CASES = ('trumpet_g5', 'trombone_g4_7')
NEIGHBORS = (
    ('トランペット', ('trumpet_f5', 'trumpet_g5', 'trumpet_a5')),
    ('トロンボーン', ('trombone_f4', 'trombone_g4_7', 'trombone_a4', 'trombone_g4_8')),
)
COLORS = {
    'target': ('目標音で持続', OUTCOMES['target'][1]),
    'other': ('別の音程で持続', OUTCOMES['other'][1]),
    'unstable': ('発振が不安定', OUTCOMES['unstable'][1]),
    'no_sustain': ('持続発振なし', OUTCOMES['no_sustain'][1]),
    'invalid': ('数値判定不能', OUTCOMES['invalid'][1]),
    'missing': ('未計算', '#FFFFFF'),
}
CURVES = (
    ('#415B96', 'o', (3, 2)),
    ('#157B6E', 's', None),
    ('#A7532E', '^', (6, 2)),
    ('#8067A6', 'D', (2, 2)),
)
CASE_LABELS = {
    'trumpet_g5': 'G5（第8倍音）',
    'trombone_g4_7': 'G4（第7倍音）',
    'trombone_g4_8': 'G4（第8倍音・第4ポジション）',
}


def grid(case):
    rows = case['trials']
    lookup = {}
    for row in rows:
        coordinate = (float(row['lip_frequency_hz']), float(row['blowing_pressure_pa']) / 1000)
        if coordinate in lookup:
            raise ValueError(f"{case['id']}: duplicate test condition {coordinate}")
        status = row['outcome']
        if status not in COLORS:
            raise ValueError(f"{case['id']}: unrecognized outcome {status}")
        lookup[coordinate] = status
    if not lookup:
        raise ValueError(f"{case['id']}: no playability trials")
    frequencies = np.array(sorted({frequency for frequency, _ in lookup}))
    pressures = np.array(sorted({pressure for _, pressure in lookup}))
    outcome = np.array([[lookup.get((frequency, pressure), 'missing') for frequency in frequencies]
                        for pressure in pressures])
    return frequencies, pressures, outcome


def width_profile(case):
    frequencies, pressures, outcomes = grid(case)
    cents = 1200 * np.log2(frequencies / case['target_hz'])
    widths = np.full(len(pressures), np.nan)
    for index, row in enumerate(outcomes):
        successes = np.flatnonzero(row == 'target')
        if len(successes):
            bands = np.split(successes, np.flatnonzero(np.diff(successes) != 1) + 1)
            widths[index] = max(cents[band[-1]] - cents[band[0]] for band in bands)
    return pressures, widths


def draw_playability(cases, validation, output):
    from matplotlib.colors import BoundaryNorm, ListedColormap

    fig, axes = plt.subplots(1, 2, sharex=True, sharey=True, figsize=(12.2, 5.4))
    fig.subplots_adjust(left=.078, right=.977, top=.708, bottom=.16, wspace=.13)
    fig.text(.078, .952, '高いGの発音範囲', fontsize=22, weight='bold', va='top')
    fig.text(.078, .873,
             '緑は目標音程から±75セント以内で持続した条件。縦の破線は目標音の周波数。',
             fontsize=10.4, color=MUTED, va='top')
    indices = {status: index for index, status in enumerate(COLORS)}
    cmap = ListedColormap([color for _, color in COLORS.values()])
    norm = BoundaryNorm(np.arange(len(cmap.colors) + 1) - .5, len(cmap.colors))
    seen = set()
    seen_validation = set()
    min_x = min_y = np.inf
    max_x = max_y = -np.inf
    for axis, case_id in zip(axes, G_CASES):
        case = cases[case_id]
        frequencies, pressures, outcomes = grid(case)
        e_x = edges(1200 * np.log2(frequencies / case['target_hz']))
        e_y = edges(pressures)
        min_x, max_x = min(min_x, e_x[0]), max(max_x, e_x[-1])
        min_y, max_y = min(min_y, e_y[0]), max(max_y, e_y[-1])
        color_index = np.array([[indices[item] for item in row] for row in outcomes])
        axis.pcolormesh(e_x, e_y, color_index, shading='flat', cmap=cmap, norm=norm)
        seen.update(outcomes.flat)
        title = ('トランペット G5（第8倍音・1＋2番）' if case_id == 'trumpet_g5'
                 else 'トロンボーン G4（第7倍音・短い第2ポジション）')
        axis.set_title(title, loc='left', fontsize=11.5, pad=7, weight='bold')
        axis.axvline(0, color=INK, lw=1, dashes=(3.2, 2.2), zorder=2)
        axis.set_axisbelow(True)
        axis.tick_params(labelsize=9, length=3)
        for row in validation:
            if row['case_id'] != case_id:
                continue
            accepted = row['outcome'] == 'target'
            seen_validation.add(accepted)
            x = 1200 * np.log2(row['lip_frequency_hz'] / case['target_hz'])
            y = row['blowing_pressure_pa'] / 1000
            axis.plot(x, y, marker='o' if accepted else 'x', linestyle='none',
                      color=INK, markeredgewidth=1.5, markerfacecolor='white', markersize=6.1, zorder=3)
    axes[0].set(xlim=(min_x, max_x), ylim=(max(0, min_y), max_y))
    axes[0].xaxis.set_major_locator(MultipleLocator(200))
    axes[0].yaxis.set_major_locator(MultipleLocator(5))
    axes[0].xaxis.set_major_formatter(StrMethodFormatter('{x:g}'))
    axes[0].yaxis.set_major_formatter(StrMethodFormatter('{x:g}'))
    handles = [Patch(facecolor=color, edgecolor='#CBD6E0' if key == 'missing' else 'none', label=label)
               for key, (label, color) in COLORS.items() if key in seen]
    handles.extend(Line2D([], [], marker='o' if accepted else 'x', linestyle='none', color=INK,
                          markerfacecolor='white', markeredgewidth=1.4, markersize=5.7,
                          label='非線形照合で成功' if accepted else '非線形照合で成功せず')
                   for accepted in (True, False) if accepted in seen_validation)
    fig.legend(handles=handles, loc='upper left', bbox_to_anchor=(.071, .845), ncol=len(handles),
               frameon=False, fontsize=8.7, columnspacing=1.05, handletextpad=.45)
    fig.supxlabel('目標音を基準にした唇の固有振動数（セント）', y=.074, fontsize=12)
    fig.supylabel('定常吹奏圧（kPa）', x=.014, fontsize=12)
    fig.text(.078, .027, '色のついた各マスは格子上の1試行。0セントは唇の設定の参照点。', color=MUTED,
             fontsize=9.1)
    save(fig, output / 'high_g_playability')


def draw_widths(cases, output):
    fig, axes = plt.subplots(1, 2, figsize=(12.2, 5.5), sharex=True, sharey=True)
    fig.subplots_adjust(left=.078, right=.977, top=.706, bottom=.165, wspace=.13)
    fig.text(.078, .954, '吹奏圧ごとの唇の許容幅', fontsize=22, weight='bold', va='top')
    fig.text(.078, .876, 'Gと隣接するF・Aを比較。目標の±75セント以内で持続した最長の連続成功帯。',
             fontsize=10.4, color=MUTED, va='top')
    max_p = max_width = 0.
    for axis, (title, case_ids) in zip(axes, NEIGHBORS):
        for case_id, (color, marker, dash) in zip(case_ids, CURVES):
            if case_id not in cases:
                continue
            case = cases[case_id]
            pressures, widths = width_profile(case)
            line, = axis.plot(pressures, widths, marker=marker, color=color, linewidth=1.9,
                              markersize=4.2, label=CASE_LABELS.get(case_id, case['note']))
            if dash:
                line.set_dashes(dash)
            max_p = max(max_p, float(pressures[-1]))
            max_width = max(max_width, float(np.nanmax(np.r_[0., widths])))
        axis.set_title(title, loc='left', fontsize=12.2, pad=8, weight='bold')
        axis.legend(loc='lower left', bbox_to_anchor=(-.014, 1.13), frameon=False,
                    handles=axis.get_lines(), ncol=2, fontsize=8.5, columnspacing=1.35,
                    handletextpad=.48, borderaxespad=0)
        axis.grid(color=GRID, linewidth=.65)
        axis.set_axisbelow(True)
        axis.tick_params(labelsize=9, length=3)
    axes[0].set_ylim(-8, max(8., max_width) * 1.05)
    axes[0].set_xlim(0, max_p + .6)
    axes[0].xaxis.set_major_locator(MultipleLocator(4))
    axes[0].yaxis.set_major_locator(MultipleLocator(100))
    axes[0].xaxis.set_major_formatter(StrMethodFormatter('{x:g}'))
    axes[0].yaxis.set_major_formatter(StrMethodFormatter('{x:g}'))
    fig.supxlabel('定常吹奏圧（kPa）', y=.075, fontsize=12)
    fig.supylabel('連続した成功点の最大幅（セント）', x=.014, fontsize=12)
    fig.text(.078, .028, '0は成功点が孤立している状態。空欄は成功点なし。線は隣接する吹奏圧の点を結ぶ目安。', color=MUTED,
             fontsize=9.1)
    save(fig, output / 'high_g_widths')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('--output-dir', type=Path)
    args = parser.parse_args()
    payload = read_json(args.input)
    cases = {case['id']: case for case in payload['cases']}
    if len(cases) != len(payload['cases']) or any(case_id not in cases for case_id in G_CASES):
        parser.error('Expected unique case IDs and both high-G cases.')
    output = args.output_dir or args.input.parent
    output.mkdir(parents=True, exist_ok=True)
    style()
    draw_playability(cases, payload.get('validation', []), output)
    draw_widths(cases, output)


if __name__ == '__main__':
    main()
