"""ベルの放射音に、合成した室内インパルス応答を畳み込んでステレオWAVを作る。"""
import argparse
from dataclasses import dataclass
from pathlib import Path

from trumpet import ROOT, np, signal
from scipy.io import wavfile


@dataclass(frozen=True)
class Room:
    decay_s: float
    diffuse_start_s: float
    diffuse_rise_s: float
    reflections_db: float
    diffuse_db: float
    # 初期反射の到達時間（ms）、左右位置（左 −1、右 +1）、相対振幅
    reflections: tuple
    seed: int


ROOMS = {
    'hall': Room(2.0, .028, .038, -10., -6., (
        (13.2, -.54, 1.), (19.1, .68, .88), (24.8, .07, .74), (31.3, -.85, .62),
        (38.6, .49, .56), (45.5, -.32, .45), (56.2, .83, .40), (66.9, -.67, .32),
    ), 536),
    'church': Room(4.5, .051, .075, -11., -1., (
        (22.7, .34, .88), (32.3, -.74, 1.), (43.8, .83, .9), (55.1, -.14, .72),
        (68.4, -.93, .64), (81.6, .56, .55), (96.1, -.38, .53), (112.2, .74, .42),
    ), 954),
}


def impulse_response(fs, room):
    """直接音を含まない左右の初期反射と、帯域ごとに減衰する後期残響。"""
    if fs < 16000:
        raise ValueError('サンプリング周波数は16 kHz以上を指定してください。')
    count = round((room.diffuse_start_s + 1.25*room.decay_s)*fs)
    early = np.zeros((count,2))
    for delay_ms, pan, strength in room.reflections:
        for channel, side in enumerate((-1,1)):
            delay = round(fs*(delay_ms*.001-side*pan*.00031))
            early[delay,channel] += strength*np.sqrt(1+side*pan)
    early = signal.sosfilt(signal.butter(2, 6500, fs=fs, output='sos'),early,axis=0)

    # 同じ雑音から相補的な4帯域を作り、高音ほど早く減衰させる。
    rng = np.random.default_rng(room.seed)
    noise = rng.standard_normal((count,2))
    time = np.maximum(0.,np.arange(count)/fs-room.diffuse_start_s)
    diffuse = np.zeros_like(early)
    previous = 0.
    for cutoff, decay_ratio, amplitude in ((300,1.12,1.), (1750,1.,1.),
                                           (4700,.77,.83), (None,.47,.52)):
        if cutoff is None:
            low = noise
        else:
            filt = signal.butter(3,cutoff,fs=fs,output='sos')
            low = signal.sosfiltfilt(filt,noise,axis=0)
        envelope = amplitude*10**(-3*time/(room.decay_s*decay_ratio))
        diffuse += (low-previous)*envelope[:,None]
        previous = low
    rise = np.sin(.5*np.pi*np.minimum(1.,time/room.diffuse_rise_s))**2
    diffuse *= rise[:,None]
    fade = round(.08*fs)
    diffuse[-fade:] *= np.cos(np.linspace(0.,np.pi/2,fade))[:,None]**2
    # 左右に共通の反射成分を持たせ、持続音での定位の偏りを抑える。
    return early + .18*early[:,::-1], diffuse + .18*diffuse[:,::-1]


def render_room(dry, fs, room):
    """音階全体で反射音の強さをそろえ、最後の音の減衰まで収録する。"""
    dry = np.asarray(dry,dtype=float)
    if dry.ndim!=1 or not np.isfinite(dry).all() or not dry.any():
        raise ValueError('信号の入ったモノラル音源を指定してください。')
    early, diffuse = impulse_response(fs,room)
    result = np.zeros((len(dry)+len(early)-1,2))
    result[:len(dry)] = dry[:,None]
    energy = np.sum(dry**2)
    for response, db in ((early,room.reflections_db),(diffuse,room.diffuse_db)):
        wet = signal.oaconvolve(dry[:,None],response,axes=0)
        result += wet * (10**(db/20)*np.sqrt(2*energy/np.sum(wet**2)))
    # 両チャンネルに共通の固定ゲインを使い、試聴時の音量差を抑える。
    peak = max(np.max(np.abs(signal.resample_poly(channel,4,1))) for channel in result.T)
    gain = min(np.sqrt(2*energy/np.sum(result**2)),.86/peak)
    return result*gain


def write_rooms(dry, fs, folder, stem, rooms):
    folder.mkdir(parents=True,exist_ok=True)
    for name in dict.fromkeys(rooms):
        stereo = render_room(dry,fs,ROOMS[name])
        path = folder/f'{stem}_{name}.wav'
        wavfile.write(path,fs,np.rint(stereo*32767).astype(np.int16))
        print(f'{path}  {len(stereo)/fs:.2f} s',flush=True)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('wav',type=Path,help='楽器モデルから出力したモノラルWAV')
    parser.add_argument('--room',nargs='+',choices=ROOMS,default=list(ROOMS))
    parser.add_argument('--output-dir',type=Path,default=ROOT/'output/room_reverb')
    args = parser.parse_args()
    rate, mono = wavfile.read(args.wav)
    if mono.dtype==np.uint8:
        mono = (mono.astype(float)-128.)/128.
    elif np.issubdtype(mono.dtype,np.signedinteger):
        mono = mono.astype(float)/np.iinfo(mono.dtype).max
    write_rooms(mono,rate,args.output_dir,args.wav.stem,args.room)
