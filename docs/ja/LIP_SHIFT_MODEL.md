# B♭チューバのシフト奏法を想定した唇モデル

Adachi–Satoのモデルは上下唇の対称運動を仮定し、上唇先端の前後方向と開閉方向を積分します。拡張では上唇と下唇の位置を独立に更新します。各唇の開閉変位を隙間から離れる向きに正として、開口面積を有効幅と上下変位の和から求めます。開口を通る流量に、上下が押しのける体積流量を加えて、同じ管内の入口境界に渡します。質量と座標が対称なら従来の式に戻ります。 [Adachi–Sato, 1996](https://doi.org/10.1121/1.414601) · [低音での排除流量の計測](https://newt.phys.unsw.edu.au/jw/reprints/Trombone1.pdf)

| 条件 | 下唇の扱い |
|---|---|
| 拘束なし | 上唇と同じ初期形状と機械定数を持ち、両方向に動く |
| リム接触 | 開閉方向に片側のばね・減衰を加える。静止時の押し付け変位0.2 mm、ばね定数は下唇の開閉方向の8倍、減衰係数は下唇の質量と角固有振動数の積の2倍 |
| 固定 | 下唇の両座標を静止位置に固定する |

リム接触は圧縮方向にだけ力を伝えます。静止時の押し付けは開口の初期値を揃えるように釣り合わせます。リム接触の係数は比較のための設定値です。実際のリム内の局所形状と摩擦を求めるには、接触変位や力の測定が必要です。軸対称の管体では、上下の唇の運動を、入口に供給される流量と圧力を介して反映します。

ペダルB♭1の8〜12 kPaで行った追加の非線形掃引には、新しい周期判定を使っています。 [強奏域での発音範囲と最高成功圧](TUBA_FF_SWEEP.md)

## 計算条件

開放運指のペダルB♭1（58.27 Hz）、管長補正 −45 mm、静止時の全開口160 µmを使用します。従来のチューバ音源で用いた発音条件を基準に、吹奏圧と上唇の固有振動数を変えます。各試行は静止状態から始めて0.48秒計算し、後半の2区間で周期性と周波数の安定性を確認します。目標音から±75セント以内の持続をB♭1と判定します。

縮約モデルで細かく掃引する段階では、微小パルス応答から得た管体の線形反射と非線形な唇を連成します。ベル軸上1 mの音圧を評価する条件には、軸対称Eulerの非線形計算とベル放射モデルを使います。音圧レベルは放射圧の持続部の実効値から、基準20 µPaで計算します。強奏時の数値判定不能は、持続発音できなかった条件と区別して記録します。

## 比較の結果

反射応答を用いた掃引は、上唇の固有振動数19点、吹奏圧14点、下唇の3条件の計798試行です。対称な自由条件を従来の式と照合すると、カップ内圧の最大差は約9.6 × 10⁻⁹ Paでした。軸対称の非線形計算でも、3.3 kPaの対称条件は従来の計算と一致しました。

| 吹奏圧と上唇の設定 | 拘束なし | リム接触 | 固定 |
|---|---:|---:|---:|
| 3.3 kPa、60.3 Hz | 102.90 dB | 100.02 dB | 99.49 dB |
| 6 kPa、60.3 Hz | 109.30 dB | 107.48 dB | 107.14 dB |
| 8 kPa、60.3 Hz | 113.26 dB | 110.76 dB | 110.35 dB |
| 9 kPa、60.3 Hz | 116.86 dB | 112.84 dB | 112.14 dB |
| 10 kPa、56 Hz | 115.85 dB | 113.84 dB | 113.52 dB |

表は、終盤でB♭1付近の発振を確認した条件の、ベル軸上1 mの音圧レベル（dB SPL）です。8 kPaではリム接触時の下唇の開閉振幅が上唇の約6.4%でした。8 kPaでは、時間刻みを約0.868 µsから約0.651 µsに短くしても、音圧レベルは0.01 dB以内で一致しました。10 kPaでは上唇の設定を60.3 Hzから56 Hzに変えた条件でも、3条件の音圧を比較しました。

9 kPa、上唇60.3 Hzでは、放射波形の終盤から求めた周波数は、拘束なし59.90 Hz、リム接触59.39 Hz、完全固定59.20 Hzでした。拘束なしでは従来の周期判定が約20 Hzを選びました。放射波形のスペクトルは前後の測定窓で約59.9 Hzにピークを示し、終盤の正規化相関も0.999でした。早い測定窓の相関は拘束なし0.984、リム接触0.999、完全固定0.998です。リム接触時の下唇の開閉振幅は上唇の約5.9%でした。

9 kPaの縮約モデルでは、上唇固有振動数19点のうち目標内で持続したのは拘束なし5点、リム接触7点、完全固定7点です。上唇60.3 Hzの拘束なしは縮約モデルで約65.25 Hz、軸対称非線形計算では約59.90 Hzでした。縮約モデルの発音範囲には管内反射の近似による違いが含まれます。

上唇60.3 Hz、10 kPaの試行は、従来の自己相関が整数倍の周期を選び、3条件とも不安定と判定しました。重なる区間のエネルギーで正規化した照合では、カップ内圧の終盤の周波数は拘束なし60.52 Hz、リム接触60.03 Hz、固定59.85 Hzでした。ベルの放射波形でも、音程付近のスペクトルピークを両測定窓で確認しました。リム接触と固定は早い測定窓から目標周期に対する相関が約0.999と0.998で、拘束なしは約0.979から終盤の約0.999に上がりました。終盤の音圧はそれぞれ119.08、116.53、115.04 dB SPLです。

上唇60.3 Hzのまま12・16 kPaで立ち上がりを緩やかにすると全条件で計算できました。カップ内圧の終盤の発振周波数は12 kPaで約61.1 Hz、16 kPaで61.6〜62.2 Hzと、設定した目標音程の範囲を上回りました。各吹奏圧では、上唇と管体の条件を揃えて下唇の拘束の効果を比較しました。演奏者がシフトと同時に調整する上唇や静止開口の個人差を調べるには、実奏の計測で条件を決める必要があります。

![9 kPaを含むペダルB♭1の反射応答掃引での発音判定](../figures/lip_shift/bb1_shift_playability.png)

![下唇を動かす条件と拘束する条件の非線形計算による比較](../figures/lip_shift/bb1_shift_nonlinear.png)

## 公開データから図を再生成する

公開データを描画するにはNumPy、SciPy、Numba、Matplotlibと日本語フォントを使います。数値の再計算にはCUDA環境を使います。 [環境の準備](../../README.md#インストール)

- [反射応答を使った798条件の全試行（JSON.gz）](../results/lip_shift/reduced_trials.json.gz)
- [対称条件と標準時間刻みの照合](../results/lip_shift/gpu_reference.json)
- [6・8・10・12 kPaの非線形計算](../results/lip_shift/gpu_refined.json)
- [上唇56 Hz・10 kPaの計算](../results/lip_shift/gpu_retuned.json)
- [8・10 kPaの時間刻みの確認](../results/lip_shift/gpu_cfl_check.json)
- [9 kPaの追加計算](../results/lip_shift/gpu_at_9kpa.json)
- [緩やかな立ち上がりでの12・16 kPaの計算](../results/lip_shift/gpu_gentle_attack.json)

```sh
python src/plot_lip_shift.py --reduced docs/results/lip_shift/reduced_trials.json.gz --output-dir output/lip_shift_study --direct docs/results/lip_shift/gpu_reference.json docs/results/lip_shift/gpu_refined.json docs/results/lip_shift/gpu_cfl_check.json docs/results/lip_shift/gpu_at_9kpa.json
```

## 再計算する

```sh
python src/scan_lip_shift.py --workers 6
python src/verify_lip_shift.py --pressures-kpa 3.3 8 12 16 --wave-speed-reserve 1.78 --output-dir output/lip_shift_study/gpu_reference
python src/verify_lip_shift.py --pressures-kpa 6 8 10 12 --wave-speed-reserve 2.6 --no-symmetry-check --output-dir output/lip_shift_study/gpu_refined
python src/verify_lip_shift.py --pressures-kpa 10 --lip-hz 56 --wave-speed-reserve 2.6 --no-symmetry-check --output-dir output/lip_shift_study/gpu_retuned
python src/verify_lip_shift.py --pressures-kpa 8 10 --wave-speed-reserve 2.6 --cfl 0.50 --save-traces --no-symmetry-check --output-dir output/lip_shift_study/gpu_cfl_check
python src/verify_lip_shift.py --pressures-kpa 9 --wave-speed-reserve 2.6 --cfl 0.50 --save-traces --no-symmetry-check --output-dir output/lip_shift_study/at_9kpa/gpu
python src/verify_lip_shift.py --pressures-kpa 16 12 --wave-speed-reserve 2.6 --attack-s 0.055 --attack-boost 0 --no-symmetry-check --output-dir output/lip_shift_study/gpu_gentle_attack
python src/plot_lip_shift.py --direct output/lip_shift_study/gpu_reference/measurements.json output/lip_shift_study/gpu_refined/measurements.json output/lip_shift_study/gpu_cfl_check/measurements.json output/lip_shift_study/at_9kpa/gpu/measurements.json
```

対称条件の照合は `gpu_reference/measurements.json` の `symmetry_check` に記録します。試行ごとの周波数、ベル軸上1 mの放射音圧、唇の変位、接触の時間比、数値エラーは、各計算の `measurements.json` に記録します。
