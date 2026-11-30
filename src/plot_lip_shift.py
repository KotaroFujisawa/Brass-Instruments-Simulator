"""Plot pedal B-flat playability and direct nonlinear shift comparisons."""
import argparse
import json
from pathlib import Path
import gzip

from trumpet import ROOT, np

import matplotlib
matplotlib.use('Agg')
from matplotlib import font_manager
import matplotlib.pyplot as plt
from matplotlib.colors import BoundaryNorm, ListedColormap
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.ticker import MaxNLocator, StrMethodFormatter


MODES = {
    'free': ('下唇の拘束なし', '#415B96'),
    'rim': ('下唇にリム接触', '#157B6E'),
    'fixed': ('下唇を固定', '#A7532E'),
}
OUTCOMES = {
    'target': ('B♭1の範囲内で持続', '#157B6E', 'o'),
    'other': ('別の音程で持続', '#E3A052', '^'),
    'no_sustain': ('持続なし', '#E7EDF3', 'v'),
    'unstable': ('発音が不安定', '#A78EC3', 'x'),
    'invalid': ('数値判定不能', '#C9556B', '+'),
}
INK, MUTED, GRID = '#17283B', '#495C70', '#E5ECF2'


def style():
    import os
    candidates = [Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts/BIZ-UDGothicR.ttc',
                  Path('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc')]
    for path in candidates:
        if path.is_file():
            font_manager.fontManager.addfont(path)
            bold = path.with_name('BIZ-UDGothicB.ttc')
            if path.name == 'BIZ-UDGothicR.ttc' and bold.is_file():
                font_manager.fontManager.addfont(bold)
            plt.rcParams['font.family'] = font_manager.FontProperties(fname=path).get_name()
            break
    plt.rcParams.update({'text.color': INK, 'axes.labelcolor': INK, 'axes.edgecolor': '#CBD6E0',
                         'xtick.color': MUTED, 'ytick.color': MUTED, 'svg.fonttype': 'path'})


def edges(values):
    values = np.asarray(values)
    if len(values) == 1:
        return np.array([values[0] - .25, values[0] + .25])
    breaks = (values[:-1] + values[1:]) / 2
    return np.r_[2 * values[0] - breaks[0], breaks, 2 * values[-1] - breaks[-1]]


def save(fig, prefix):
    for ext in ('.png', '.svg'):
        fig.savefig(prefix.with_suffix(ext), dpi=190)
    plt.close(fig)


def draw_map(data, output):
    x, y = data['lips_hz'], data['pressures_kpa']
    outcomes = {status: i for i, status in enumerate(OUTCOMES)}
    levels = ListedColormap([color for _, color, _ in OUTCOMES.values()])
    norm = BoundaryNorm(np.arange(len(OUTCOMES) + 1) - .5, levels.N)
    target = data['note']['target_hz']
    fig, axes = plt.subplots(1, 3, figsize=(13.8, 5.12), sharex=True, sharey=True)
    fig.subplots_adjust(left=.071, right=.98, top=.665, bottom=.185, wspace=.16)
    fig.text(.070,.945,'B♭チューバのペダルB♭1  下唇の拘束と発音範囲',
             va='top',fontsize=22,fontweight='bold')
    fig.text(.070,.857,'管体の戻り波を線形応答で近似した掃引。縦の破線は目標音58.27 Hz。',
             va='top',fontsize=10.6,color=MUTED)
    handles = [Patch(facecolor=color,edgecolor='none',label=label)
               for label,color,_ in OUTCOMES.values()]
    fig.legend(handles=handles,loc='upper left',bbox_to_anchor=(.065,.813),
               ncol=len(handles),frameon=False,fontsize=9.6,columnspacing=1.4)
    for axis, (mode,(title,_)) in zip(axes,MODES.items()):
        trials = [row for row in data['rows'] if row['mode']==mode]
        grid = {(row['lip_frequency_hz'], row['blowing_pressure_pa']): outcomes[row['outcome']]
                for row in trials}
        if len(grid)!=len(x)*len(y):
            raise ValueError('A plotted grid is missing a measured condition.')
        cells = [[grid[f,p*1000] for f in x] for p in y]
        axis.pcolormesh(edges(x),edges(y),cells,shading='flat',cmap=levels,norm=norm)
        axis.set_title(title,loc='left',fontsize=12,fontweight='bold',pad=7)
        axis.set_xticks([44, 50, 56, 62, 68, 74, 78])
        axis.set_yticks([0,4,8,12,16,20])
        axis.set_ylim(0,21)
        axis.axvline(target,linewidth=1.,color=INK,dashes=(3.5,2.5),zorder=3)
        axis.tick_params(labelsize=9,length=3)
    fig.supxlabel('上唇の固有振動数（Hz）',y=.087,fontsize=12)
    fig.supylabel('定常吹奏圧（kPa）',x=.012,fontsize=12)
    fig.text(.070,.033,'緑は目標の±75セント以内。赤の試行は数値的に判定できず、発音範囲から除外。',
             color=MUTED,fontsize=9.1)
    save(fig,output/'bb1_shift_playability')


def draw_direct(payloads, output):
    compared = {(row['blowing_pressure_pa'], row['lower_lip_mode']): row
                for payload in payloads for row in payload['trials'] if row['lower_lip_mode'] in MODES}
    rows = list(compared.values())
    if not rows:
        raise ValueError('The nonlinear reports have no valid trials to plot.')
    conditions = {payload['note']['lip_frequency_hz'] for payload in payloads}
    if len(conditions) != 1:
        raise ValueError('Compare one upper-lip frequency per nonlinear figure.')
    pressures = sorted({p for payload in payloads for p in payload['pressures_kpa']})
    target = rows[0]['target_hz']
    fig, axes = plt.subplots(1,3,figsize=(14.1,5.35))
    fig.subplots_adjust(left=.070,right=.974,top=.658,bottom=.184,wspace=.29)
    fig.text(.068,.949,'B♭チューバのペダルB♭1  非線形の管体を使った照合',
             va='top',fontsize=22,fontweight='bold')
    fig.text(.068,.863,'管体・運指・初期開口と上唇60.3 Hzを共通にし、静止状態から強いアタックで発音。',
             va='top',fontsize=10.8,color=MUTED)
    mode_keys = [Line2D([],[],color=color,marker='o',linestyle='none',label=title)
                 for title,color in MODES.values()]
    shown_outcomes = {row['outcome'] for row in rows}
    outcome_keys = [
        Line2D([], [], color=MUTED, marker=marker, linestyle='none',
               label='従来の周期判定で不安定' if status == 'unstable' else label)
        for status, (label, _, marker) in OUTCOMES.items() if status in shown_outcomes
    ]
    fig.legend(handles=mode_keys+outcome_keys,loc='upper left',bbox_to_anchor=(.063,.815),
               ncol=len(mode_keys)+len(outcome_keys),frameon=False,fontsize=9.4,columnspacing=1.3)

    pressure = lambda r: r['blowing_pressure_pa'] / 1000.
    def period(row):
        normalized = row.get('overlap_normalized_period', {}).get('cup_late', {})
        return normalized.get('frequency_hz') or row['cup_frequency_hz']

    metrics = (('カップ内圧の終盤の周期','周波数（Hz）',period),
               ('ベル軸上1 mの放射音圧','音圧レベル（dB SPL）',lambda r:r['radiated_spl_db']),
               ('下唇と上唇の開閉振幅比','下唇／上唇（%）',
                lambda r:100*r['lower_upper_opening_rms_ratio']
                if r['lower_upper_opening_rms_ratio'] is not None else None))
    for axis,(title,ylabel,value) in zip(axes,metrics):
        for row in rows:
            datum = value(row)
            if datum is not None:
                _,color = MODES[row['lower_lip_mode']]
                marker = OUTCOMES[row['outcome']][2]
                axis.scatter(pressure(row),datum,color=color,marker=marker,
                             s=38,linewidths=1.15,zorder=3)
        axis.set_ylabel(ylabel)
        axis.set_title(title,loc='left',fontsize=12,fontweight='bold',pad=8)
        axis.set_axisbelow(True)
        axis.grid(color=GRID, linewidth=.7)
        axis.tick_params(labelsize=9,length=3)
        axis.yaxis.set_major_locator(MaxNLocator(6))
        axis.set_xticks(pressures)
        axis.xaxis.set_major_formatter(StrMethodFormatter('{x:g}'))
    axes[0].axhspan(target*2**(-75/1200),target*2**(75/1200),facecolor='#DEEEE9',zorder=0)
    axes[0].axhline(target,color=INK,linewidth=.85,dashes=(3.5,2.5))
    fig.supxlabel('定常吹奏圧（kPa）',y=.084,fontsize=12)
    fig.text(.068,.034,'帯は目標音±75セント。正規化相関の照合値があれば周波数に使用。数値判定不能の試行は空欄。',
             color=MUTED,fontsize=9.1)
    save(fig,output/'bb1_shift_nonlinear')


def read_json(path):
    if path.suffix == '.gz':
        with gzip.open(path, 'rt', encoding='utf-8') as stream:
            return json.load(stream)
    return json.loads(path.read_bytes())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir',type=Path,default=ROOT/'output'/'lip_shift_study')
    parser.add_argument('--reduced', type=Path, help='Read a reduced sweep from JSON or JSON.gz.')
    parser.add_argument('--direct',type=Path,nargs='*',default=[])
    args = parser.parse_args()
    style()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    data = read_json(args.reduced or args.output_dir / 'reduced_trials.json')
    draw_map(data,args.output_dir)
    if args.direct:
        draw_direct([read_json(path) for path in args.direct],args.output_dir)


if __name__=='__main__':
    main()
