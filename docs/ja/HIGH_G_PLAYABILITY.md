# トランペットとトロンボーンの高いGの発音範囲

トランペットは実音G5（783.99 Hz、記譜A5、第1・第2ピストンの第8倍音）、トロンボーンは実音G4（392.00 Hz、第7倍音、短い第2ポジション）を比較しました。Conn 8H・Denis Wick 5ALのモデルでは、第1ポジションからスライドを70.26 mm伸ばすと、入力インピーダンスの第7共鳴がG4に合いました。第4ポジションで第8倍音を使うG4も同じモデルで計算しました。 [ヤマハのトランペット運指表](https://www.yamaha.com/ja/musical_instrument_guide/common/images/trumpet/fingering.pdf#page=1) · [トロンボーンの第7倍音の奏法資料](https://apps.texasbandmasters.org/archives/pdfs/clinic/2017_scott.pdf#page=4)

## 発音範囲と唇の許容幅

吹奏圧を0.5〜22 kPaの24点、唇の固有振動数を目標音の0.72〜1.34倍の32点で調べました。各条件は静止から0.48秒間計算し、持続部の前後2区間から発振の安定性を判定しました。主掃引は、非線形な唇の運動と、軸対称モデルの微小パルス応答から求めた管体の戻り波を連成します。トランペットのF5・G5・A5は既存のBach 5Cモデルの結果を使い、管長補正は −23 mmです。トロンボーンのF4・G4・A4とG4の別運指は、管長補正0 mmで再計算しました。各ケースは768条件です。 [10楽器の発音範囲と共通条件](PLAYABILITY.md)

![トランペットG5とトロンボーンG4の発音範囲](../figures/high_g/high_g_playability.png)

表の幅は、固定した吹奏圧で、連続して目標音を維持できた唇の固有振動数の最長区間を、端の格子点どうしのセント差で表した値です。各試行の合否には、発振周波数が目標音からどの程度ずれてよいかを別に指定します。

| 吹奏圧・許容する音程差 | トランペットG5 | トロンボーンG4 |
|---|---:|---:|
| 10 kPa・±75セント | 133セント | 240セント |
| 10 kPa・±25セント | 32セント | 168セント |
| 12 kPa・±75セント | 262セント | 208セント |
| 12 kPa・±25セント | 128セント | 172セント |

10 kPa・±75セントでは、両楽器でGの幅はFより狭く、Aより広くなりました。トランペットのF5・G5・A5は順に303・133・32セント、トロンボーンのF4・G4・A4は347・240・204セントです。

![F・G・Aの連続成功帯の幅と吹奏圧](../figures/high_g/high_g_widths.png)

管内伝搬も非線形にした照合では、両楽器の10・12 kPaから選んだ6点すべてで、±75セントの主掃引と同じ判定になりました。たとえばトランペットの12 kPaでは、唇の固有振動数831.03 Hzで774.75 Hz、752.63 Hzで695.24 Hzに発振しました。図の○は非線形照合でも目標音付近で持続した点、×は目標音から外れた点です。

## トランペットのE♭5・F5・G5の最低成功圧

同じB♭トランペットで、実音E♭5・F5・G5（記譜F5・G5・A5）を個別に静止状態から発音させた既存データを集計しました。最低成功圧は、掃引した圧力のうち、少なくとも1つの唇の設定で目標の音程範囲内に持続した最小値です。

| 許容する音程差 | E♭5 | F5 | G5 | E♭→Fの差 | F→Gの差 |
|---|---:|---:|---:|---:|---:|
| ±75セント | 5 kPa | 6 kPa | 7 kPa | +1 kPa | +1 kPa |
| ±25セント | 5 kPa | 6 kPa | 9 kPa | +1 kPa | +3 kPa |

8 kPa・±75セントでは、32点の唇の設定のうち、E♭5で9点、F5で7点、G5で1点が成功しました。狙った音程を±25セントに絞ると、G5の最低成功圧の上がり方が大きくなります。吹奏中のF5からG5へ移るスラーの必要圧は、F5の発振を初期状態にする遷移計算で調べる量です。 [最低成功圧と成功点数の集計](../results/high_g/eb_f_g_onset.json) · [元の掃引データ](../results/playability/allbrass_playability_trials.csv.gz)

## 図を再生成する

公開データから、GPUを使わずにPNGとSVGを再生成できます。リポジトリのルートから実行します。

```sh
python src/plot_high_g_playability.py docs/results/high_g/high_g_results.json.gz --output-dir output/high_g_playability
```

[7ケースの計算データと非線形照合結果](../results/high_g/high_g_results.json.gz) · [吹奏圧ごとの許容幅の集計](../results/high_g/high_g_statistics.json)

## 再計算する

第1コマンドでは、公開済みのトランペットの掃引結果を読み込み、トロンボーンの4ケースを計算します。第2コマンドでは、トランペットとトロンボーンのGについて、代表点の軸対称非線形計算を実行します。CUDA環境は[インストール手順](../../README.md#インストール)に従ってください。

```sh
python src/scan_high_g.py --output-dir output/high_g_playability
python src/scan_high_g.py --validate --output-dir output/high_g_playability
python src/plot_high_g_playability.py output/high_g_playability/high_g_results.json --output-dir output/high_g_playability
```
