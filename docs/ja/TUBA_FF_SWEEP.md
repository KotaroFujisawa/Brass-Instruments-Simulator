# B♭チューバのペダルB♭1の強奏時の発音範囲

[下唇のリム接触を扱うモデル](LIP_SHIFT_MODEL.md)を使い、吹奏圧8〜12 kPaで、B♭1の範囲で持続する条件を比較します。二次元軸対称の圧縮性Euler計算で管内の伝搬を更新し、返ってきた圧力を上下唇の境界条件へ戻します。ベル軸上1 mの放射音は同じ放射条件で求めます。

## 比較条件

- 同じ開放運指、管長補正 −45 mm、2,416セルの管体、静止開口160 µmを使います。
- 定常吹奏圧は8〜12 kPaを0.5 kPa刻み、上唇の固有振動数は48、52、56、60.3、64 Hzです。拘束を加える前の上下唇の機械定数は対称に揃えます。
- リム接触条件では下唇の開閉方向に片側のばねと減衰を加えます。拘束なしとリム接触を同じ吹奏圧と上唇の設定で比較します。
- 各試行は静止状態から0.48秒計算します。圧力の立ち上がりは6.5 ms、過渡増圧45%、過渡成分の減衰28 msです。

## 発振と音程の判定

カップ内圧と放射音について、0.23〜0.35秒と0.35〜0.47秒の二つの窓で周期性を確認します。相関は波形が重なる区間のエネルギーで正規化します。有力な周期候補が複数ある場合、スペクトルを照合して実際の副調波を区別します。B♭1（58.27 Hz）から±75セント以内で持続した格子点を成功とします。別の音程での持続、不安定、持続なし、数値判定不能はそれぞれ記録します。

各図の最高成功圧は、選んだ上唇固有振動数でB♭1の持続を確認した最高の格子圧です。12 kPaで成功した条件では、掃引上端での持続を確認しました。圧力の上限を特定するには、12 kPaより上を調べる必要があります。唇の許容幅は、隣り合う成功格子点の両端の距離で示します。発音範囲図と許容幅の集計には0.5 kPa刻みの基本格子を使い、最高成功圧の図には60.3 Hzでの追加の吹奏圧も反映します。

## 今回の計算結果

基本の90条件のうち84条件を新規計算し、8・9・10 kPaの上唇60.3 Hzにある6条件は同じ設定の波形を再判定しました。新規の基本格子はCFL設定0.73、波速上限の予備係数2.6です。再利用した6条件はCFL設定0.50です。いずれの試行にもソルバーエラーはありませんでした。基本格子でB♭1を持続した点は各条件18/45点です。

| 吹奏圧 | 拘束なしで成功した上唇設定 | リム接触ありで成功した上唇設定 |
|---:|---|---|
| 8 kPa | 60.3 Hz | 56、60.3、64 Hz |
| 9 kPa | 52、56、60.3 Hz | 56、60.3 Hz |
| 11 kPa | 52、56 Hz | 56、60.3 Hz |
| 12 kPa | 52、56 Hz | 56 Hz |

上唇60.3 Hzで10.75、11.25 kPaを追加しました。最高成功圧は拘束なし10.50 kPa、リム接触あり11.25 kPaです。次の試行点はそれぞれ10.75、11.50 kPaで、B♭1の持続基準から外れました。上唇の設定を変えると、両条件とも56 Hzで掃引上端の12 kPaに達します。12 kPa・56 Hzの放射音は拘束なし59.74 Hz・120.27 dB SPL、リム接触59.28 Hz・117.81 dB SPLでした。

別の照合では、拘束前の下唇の固有振動数と有効質量を60.3 Hzの設定に保ち、上唇だけを54、56、58 Hzに変えました。拘束なしで成功したのは56 Hzの1点、リム接触で成功したのは54、56、58 Hzの3点です。上唇56 Hzでは両条件で12 kPaに達し、放射音の周期周波数は拘束なし60.47 Hz、リム接触59.17 Hzでした。この照合はCFL設定0.50で計算しました。

今回のモデルでは、上唇の設定を固定するとリム接触によって最高成功圧が上がる例がありました。最も広い連続成功帯と、その帯が現れる吹奏圧は、上下唇の設定によって変わります。シフト奏法をした奏者の実際の強奏域を推定するには、唇の機械特性や開口を計測して設定を合わせる必要があります。

![吹奏圧と上唇の固有振動数の試行ごとの発音判定](../figures/lip_shift/bb1_nonlinear_playability.png)

![上唇の設定ごとの最高成功圧と吹奏圧ごとの許容幅](../figures/lip_shift/bb1_nonlinear_pressure_limit.png)

## 公開データから図を再生成する

- [基本90条件の全試行（JSON.gz）](../results/lip_shift/tuba_ff_sweep.json.gz)
- [上唇60.3 Hzで吹奏圧を細かくした4条件](../results/lip_shift/pressure_refinement.json)
- [下唇の固有振動数を固定した12 kPaの6条件](../results/lip_shift/fixed_lower_resonance.json)
- [成功帯と最高成功圧の集計](../results/lip_shift/bb1_nonlinear_summary.json)

```sh
python src/plot_tuba_ff_sweep.py docs/results/lip_shift/tuba_ff_sweep.json.gz --refinement docs/results/lip_shift/pressure_refinement.json --output-dir output/tuba_ff_sweep
```

## 再計算する

```sh
python src/sweep_tuba_ff.py --output-dir output/tuba_ff_sweep
python src/sweep_tuba_ff.py --assess --output-dir output/tuba_ff_sweep
python src/sweep_tuba_ff.py --pressures-kpa 10.75 11.25 --lip-hz 60.3 --output-dir output/tuba_ff_sweep/pressure_refinement
python src/sweep_tuba_ff.py --assess --output-dir output/tuba_ff_sweep/pressure_refinement
python src/sweep_tuba_ff.py --pressures-kpa 12 --lip-hz 54 56 58 --lower-hz 60.3 --cfl 0.50 --output-dir output/tuba_ff_sweep/fixed_lower_resonance
python src/sweep_tuba_ff.py --assess --output-dir output/tuba_ff_sweep/fixed_lower_resonance
python src/plot_tuba_ff_sweep.py output/tuba_ff_sweep/sweep.json --refinement output/tuba_ff_sweep/pressure_refinement/sweep.json
```

最初のコマンドはCUDAで基本90条件を計算し、`raw_sweep.json` と波形を追記します。同じフォルダーを指定すると、保存していない条件から再開できます。判定の結果は `sweep.json`、図に使った成功帯と最高成功圧は `bb1_nonlinear_summary.json` に保存します。

公開計算と同じ6試行の波形を再利用する場合は、[シフト奏法の再計算手順](LIP_SHIFT_MODEL.md#再計算する)で8・9・10 kPaの波形を作り、基本格子の最初のコマンドを次に置き換えます。再利用した6条件のCFL設定は0.50で、新規84条件のCFL設定は0.73です。

```sh
python src/sweep_tuba_ff.py --output-dir output/tuba_ff_sweep --seed output/lip_shift_study/gpu_cfl_check output/lip_shift_study/at_9kpa/gpu
```
