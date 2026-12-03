"""Plot nonlinear double-buzz trials and selected radiated waveforms."""

import argparse
import gzip
import json
from pathlib import Path

from plot_lip_shift import GRID, INK, MUTED, np, plt, save, style
from matplotlib.lines import Line2D
from matplotlib.ticker import MaxNLocator


INSTRUMENTS = {'trumpet': 'トランペット B♭4', 'trombone': 'トロンボーン B♭3'}
STATES = {
    'ordinary_target': ('目標音で持続', '#157B6E', 'o'),
    'period_doubling': ('周期倍化が持続', '#A13D77', 'D'),
    'two_tones': ('二周波成分が持続', '#B34C1D', 'P'),
    'cup_period_doubling': ('カップで周期倍化・放射とは判定不一致', '#A13D77', 'd'),
    'transient': ('時間窓で判定が変化', '#9D701B', '^'),
    'other': ('別の音程で持続', '#405A97', 's'),
    'irregular': ('不規則または信号間で不一致', '#785C9A', 'v'),
    'no_sustain': ('持続発振なし', '#687789', 'x'),
    'invalid': ('数値判定不能', '#283747', '+'),
}
INTEREST = ('period_doubling', 'two_tones', 'cup_period_doubling', 'transient',
            'irregular', 'ordinary_target', 'other', 'no_sustain')
CUP_SPECTRUM = '#405A78'
WINDOW_LABELS = {'attack': 'アタック', 'onset': '立ち上がり後', 'early': '持続部前半',
                 'late': '持続部後半'}


def state(row):
    return row.get('diagnosis', {}).get('classification', row.get('classification', 'invalid'))


def display_state(row):
    result = state(row)
    channels = row.get('diagnosis', {}).get('channel_classifications', {})
    if result == 'irregular' and channels.get('cup') == 'period_doubling':
        return 'cup_period_doubling'
    return result


def setting(row):
    return row['lip_frequency_hz'], row['lower_frequency_ratio']


def style_axis(axis):
    axis.grid(color=GRID, linewidth=.65)
    axis.set_axisbelow(True)
    axis.tick_params(labelsize=9, length=3)


def draw_state(rows, output):
    groups = {name: [row for row in rows if row['instrument'] == name] for name in INSTRUMENTS}
    known = {display_state(row) for row in rows}
    legend = [Line2D([], [], marker=marker, color=color, label=label, linestyle='none',
                     markerfacecolor='white' if key == 'cup_period_doubling' else color,
                     markersize=6) for key, (label, color, marker) in STATES.items() if key in known]
    n_settings = max(len({setting(row) for row in group}) for group in groups.values())
    fig, axes = plt.subplots(1, 2, sharex=True, figsize=(12.0, max(4.8, 2.2 + n_settings*.28)))
    top = .72 - .036 * ((len(legend) - 1) // 4)
    fig.subplots_adjust(left=.115, right=.974, top=top, bottom=.18, wspace=.35)
    fig.text(.073, .96, 'B♭を狙ったときの発振状態', fontsize=21, weight='bold', va='top')
    fig.text(.073, .887, '軸対称・非線形モデルで計算した条件を1点ずつ表示。',
             color=MUTED, fontsize=10.4, va='top')
    fig.legend(handles=legend, loc='upper left', bbox_to_anchor=(.067, .852),
               ncol=min(4, len(legend)), frameon=False, fontsize=9.4, columnspacing=1.4)
    for axis, (name, title) in zip(axes, INSTRUMENTS.items()):
        group = groups[name]
        positions = {item: index for index, item in enumerate(sorted({setting(row) for row in group}))}
        axis.set_title(title, loc='left', fontsize=12, pad=9, weight='bold')
        axis.set_yticks(list(positions.values()),
                        [f'{frequency:.1f} Hz  /  {ratio:g}' for frequency, ratio in positions])
        if group:
            axis.set_ylim(-.56, len(positions) - .44)
        else:
            axis.text(.5, .5, '試行なし', ha='center', va='center', transform=axis.transAxes)
        for row in group:
            key = display_state(row)
            _, color, marker = STATES[key]
            face = 'white' if key == 'cup_period_doubling' else color
            axis.plot(row['blowing_pressure_kpa'], positions[setting(row)], linestyle='none',
                      marker=marker, color=color, markerfacecolor=face, markersize=7.2,
                      markeredgewidth=1.4)
        style_axis(axis)
        axis.xaxis.set_major_locator(MaxNLocator(nbins=7))
    pressures = [row['blowing_pressure_kpa'] for row in rows]
    padding = max(.22, (max(pressures) - min(pressures)) * .07)
    axes[0].set_xlim(max(0., min(pressures) - padding), max(pressures) + padding)
    fig.supxlabel('定常吹奏圧（kPa）', y=.091, fontsize=11.3)
    fig.text(.073, .032, '縦軸の各行は「上唇の固有振動数 / 下唇と上唇の固有振動数の比」。空欄は試行なし。',
             color=MUTED, fontsize=9.3)
    save(fig, output / 'doublebuzz_state')


def detail_window(row):
    diagnosis = row['diagnosis']
    if state(row) == 'transient':
        windows = diagnosis['windows']
        for name in ('attack', 'onset', 'early', 'late'):
            if any(result['classification'] in ('period_doubling', 'two_tones')
                   for result in windows.get(name, {}).values()):
                return name
        early = windows['early']['radiation']['classification']
        late = windows['late']['radiation']['classification']
        if early != late and early not in ('no_sustain', 'invalid'):
            return 'early'
    return 'late'


def example_paths(rows, source, requested):
    available = {}
    waves = source.parent / 'waves'
    for row in rows:
        if row.get('waveform') and row.get('diagnosis'):
            path = waves / row['waveform']
            if path.is_file():
                available[row['id']] = (row, path)
    if requested:
        missing = [item for item in requested if item not in available]
        if missing:
            raise ValueError(f'Available waveforms do not include {", ".join(missing)}')
        return [available[item] for item in requested]
    examples = []
    for instrument in INSTRUMENTS:
        group = [item for item in available.values() if item[0]['instrument'] == instrument]
        if not group:
            continue
        def priority(item):
            row = item[0]
            name = detail_window(row)
            metrics = row['diagnosis']['windows'][name]['radiation']
            return (INTEREST.index(display_state(row)), -float(metrics.get('half_to_carrier') or 0.),
                    -float(metrics['rms_pa']))

        group = sorted((item for item in group if display_state(item[0]) in INTEREST), key=priority)
        if not group:
            continue
        primary = group[0]
        row = primary[0]
        examples.append(primary)
        controls = [item for item in group[1:] if state(item[0]) != state(row)
                    and state(item[0]) in ('ordinary_target', 'no_sustain', 'other')]
        if controls:
            def distance(item):
                control = item[0]
                frequency, ratio = setting(row)
                control_frequency, control_ratio = setting(control)
                return (state(control) != 'ordinary_target', abs(control_ratio - ratio),
                        abs(control_frequency / frequency - 1.),
                        abs(control['blowing_pressure_kpa'] - row['blowing_pressure_kpa']))
            examples.append(min(controls, key=distance))
    return examples


def draw_examples(examples, output):
    fig, axes = plt.subplots(len(examples), 2, figsize=(12., 1.74 + 2.02*len(examples)),
                            squeeze=False)
    top = 1. - 1.06 / fig.get_figheight()
    bottom = .96 / fig.get_figheight()
    fig.subplots_adjust(left=.092, right=.974, top=top, bottom=bottom, hspace=.82, wspace=.22)
    fig.text(.073, .987, '放射音の波形と、放射音・カップ内圧のスペクトル', fontsize=21,
             weight='bold', va='top')
    for (wave_axis, spec_axis), (row, path) in zip(axes, examples):
        label, color, _ = STATES[display_state(row)]
        selected = detail_window(row)
        diagnosis = row['diagnosis']
        start, end = diagnosis['window_times_s'][selected]
        with np.load(path) as fields:
            fs = int(fields['fs'])
            interval = slice(round(start*fs), round(end*fs))
            radiation = fields['radiated_pa'][interval]
            cup = fields['cup_pa'][interval]
        centered = radiation - radiation.mean()
        target = row['target_hz']
        clip_length = min(len(centered), round(8. * fs / target))
        clip_start = (len(centered) - clip_length) // 2
        time = np.arange(clip_length) * (1000. / fs)
        wave_axis.plot(time, centered[clip_start:clip_start + clip_length], color=color, lw=1.15)
        title = (f"{INSTRUMENTS[row['instrument']]}  ·  {row['blowing_pressure_kpa']:g} kPa"
                 f"  ·  {row['lip_frequency_hz']:.1f} Hz  ·  比 {row['lower_frequency_ratio']:g}")
        wave_axis.set_title(title, loc='left', fontsize=9.7, weight='bold', pad=7)
        spec_axis.set_title(f'{label}  ·  {WINDOW_LABELS[selected]} {start:.2f}〜{end:.2f} s', loc='left',
                            fontsize=9.7, color=color, pad=7)
        for samples, color_spec, dash in ((cup, CUP_SPECTRUM, '--'), (radiation, color, '-')):
            nfft = 1 << (4*len(samples) - 1).bit_length()
            spectrum = np.abs(np.fft.rfft((samples - samples.mean()) * np.hanning(len(samples)), nfft))
            relative = spectrum / max(np.finfo(float).tiny, spectrum.max())
            frequencies = np.fft.rfftfreq(nfft, d=1./fs) / target
            visible = frequencies <= 4.25
            spec_axis.plot(frequencies[visible], 20*np.log10(np.maximum(relative[visible], 1.e-5)),
                           color=color_spec, lw=1.05, linestyle=dash)
        spec_axis.axvline(.5, color='#A6B6C5', linewidth=.85, linestyle=':')
        spec_axis.axvline(1., color='#A6B6C5', linewidth=.85, linestyle=':')
        spec_axis.set(xlim=(0, 4.2), ylim=(-64., 3.), yticks=(-60, -40, -20, 0),
                      xticks=(0, .5, 1., 2., 3., 4.))
        wave_axis.set(xlim=(0., time[-1]), ylabel='放射圧（Pa）')
        wave_axis.yaxis.set_major_locator(MaxNLocator(nbins=4))
        spec_axis.set_ylabel('相対振幅（dB）')
        for axis in (wave_axis, spec_axis):
            style_axis(axis)
    axes[-1][0].set_xlabel('抜粋内の時間（ms）')
    axes[-1][1].set_xlabel('周波数 / 目標音の周波数')
    fig.text(.073, .16 / fig.get_figheight(),
             '波形は解析窓の中央を抜粋。スペクトルは放射音（実線）とカップ内圧（破線）を各最大値で正規化。',
             color=MUTED, fontsize=9.25)
    save(fig, output / 'doublebuzz_examples')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path)
    parser.add_argument('--example', action='append', metavar='TRIAL_ID')
    args = parser.parse_args()
    read = gzip.open if args.input.suffix == '.gz' else open
    with read(args.input, 'rt', encoding='utf-8') as report:
        rows = json.load(report)['trials']
    if not rows or any(row['instrument'] not in INSTRUMENTS or state(row) not in STATES for row in rows):
        parser.error('The report must contain trials with recognized instruments and diagnoses.')
    output = args.output_dir or args.input.parent
    output.mkdir(parents=True, exist_ok=True)
    style()
    draw_state(rows, output)
    examples = example_paths(rows, args.input, args.example)
    if examples:
        draw_examples(examples, output)


if __name__ == '__main__':
    main()
