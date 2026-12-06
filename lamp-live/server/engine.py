"""照明エンジン。画面からの操作を状態に反映し、毎フレーム各灯の明るさを決める。

出力の決め方(上から優先):
  1. 全消灯(blackout)中は 0
  2. フラッシュ(bump)を押している間は 100
  3. それ以外は max(パターン × パターン量, 手動フェーダー) × マスター
"""
import random
import time

from . import config, patterns


class Engine:
    def __init__(self):
        self.pattern = None        # 再生中のパターン key(None=停止)
        self.pattern_level = 100.0
        self.speed = 1.0           # 速さ倍率
        self.master = 100.0
        self.pwm_freq = 141        # ESP の PWM 周波数(Hz)。ファームの起動時の値と同じ
        self.gamma = 2.2           # ESP のガンマ。1.0 で画面の%がそのまま出力の割合になる
        self.manual = dict.fromkeys(config.KEYS, 0.0)   # 手動フェーダー(チャンネルkey → %)
        self.trim = dict(config.TRIM)                   # 灯ごとの明るさの上限(%)。出力に掛ける
        self.floor = dict(config.FLOOR)                 # 灯ごとの下限(%)。点いている間はこの値より暗くしない
        self.bump = False
        self.blackout = False
        self.out = [0.0] * len(config.KEYS)              # config.KEYS と同じ並び
        self.mirror = config.MIRROR is not None          # 左右対称モード(構成が対応していれば既定でON)
        self._pt = 0.0             # 速さを掛けて積算したパターン時間
        self.split = False         # 左ビート・右演奏: 左は一定のビートを刻み、右は手動(キーボード等)だけで光る
        self._bt = 0.0             # 左ビートの拍の時間(速さを掛けて積算)
        self.shuffle = False       # ランダム再生(一定時間ごとに別のパターンへ切り替える)
        self.shuffle_sec = 10.0    # ランダム再生の切り替え間隔(秒)
        self.shuffle_pool = None   # ランダム再生で選ぶパターンの key 一覧(None=全部)
        self._shuf_t = 0.0
        self._prev = None          # 切り替え前のパターン [key, パターン時間]。混ぜ終わるまで計算を続ける
        self._xf = 0.0             # 混ぜ終わるまでの残り秒数
        self._taps = []

    # ---- 画面からの操作 ----
    def handle(self, m):
        t = m.get("t")
        if t == "pattern":
            self.shuffle = False   # パターンを手で選んだらランダム再生をやめる
            self._prev = None
            key = m.get("name")
            if key in patterns.BY_KEY:
                if key != self.pattern:
                    patterns.BY_KEY[key].reset()
                    self._pt = 0.0
                self.pattern = key
            else:
                self.pattern = None
        elif t == "shuffle":
            self.shuffle = bool(m.get("on"))
            pool = [k for k in (m.get("pool") or []) if k in patterns.BY_KEY]
            self.shuffle_pool = pool if len(pool) >= 2 else None
            if self.shuffle:
                self._next_random()
        elif t == "manual":
            for k in config.KEYS:
                if k in m:
                    self.manual[k] = _clip(m[k])
        elif t == "set":
            k, v = m.get("key"), m.get("value")
            if k == "master":
                self.master = _clip(v)
            elif k == "pattern_level":
                self.pattern_level = _clip(v)
            elif k == "speed":
                self.speed = max(0.1, min(8.0, float(v)))
            elif k == "pwm_freq":
                self.pwm_freq = int(max(50, min(19000, float(v))))
            elif k == "gamma":
                self.gamma = round(max(0.3, min(3.0, float(v))), 2)
            elif k == "floor" and isinstance(v, dict):
                for ck, cv in v.items():
                    if ck in self.floor:
                        self.floor[ck] = _clip(cv)
            elif k == "trim" and isinstance(v, dict):
                for ck, cv in v.items():
                    if ck in self.trim:
                        self.trim[ck] = _clip(cv)
            elif k == "shuffle_sec":
                self.shuffle_sec = max(2.0, min(120.0, float(v)))
            elif k == "split":
                self.split = bool(v)
                if self.split:
                    patterns.BY_KEY["beat"].reset()
                    self._bt = 0.0
            elif k == "mirror":
                self.mirror = bool(v) and config.MIRROR is not None
        elif t == "bump":
            self.bump = bool(m.get("on"))
        elif t == "blackout":
            self.blackout = bool(m.get("on"))
        elif t == "tap":
            self._tap()
        elif t == "reset":  # 全設定を起動直後の値に戻す(消灯・パターン停止を含む)
            self.__init__()
        elif t == "panic":  # すべて止めて消す
            self.pattern = None
            self.shuffle = False
            self._prev = None
            self.manual = dict.fromkeys(config.KEYS, 0.0)
            self.bump = False
            self.blackout = False

    XFADE = 1.0   # ランダム再生で前後のパターンを混ぜる秒数

    def _next_random(self):
        """今と違うパターンを無作為に選び、前のパターンから XFADE 秒かけて移る。"""
        cands = [k for k in (self.shuffle_pool or [p.key for p in patterns.ALL]) if k != self.pattern]
        key = random.choice(cands)
        self._prev = [self.pattern, self._pt] if self.pattern else None
        self._xf = self.XFADE if self._prev else 0.0
        patterns.BY_KEY[key].reset()
        self.pattern, self._pt, self._shuf_t = key, 0.0, 0.0

    def _pattern_vals(self, key, pt, dt, n):
        pobj = patterns.BY_KEY[key]
        if self.mirror and not pobj.spatial:
            # 位置の数だけ計算し、同じ位置の左右の灯に同じ値を出す
            vals = pobj(pt, dt * self.speed, max(config.MIRROR) + 1)
            return [vals[s] for s in config.MIRROR]
        return list(pobj(pt, dt * self.speed, n))

    def _tap(self):
        """タップの間隔を、再生中パターンの1周期に合わせる。"""
        now = time.monotonic()
        self._taps = [x for x in self._taps if now - x < 2.5] + [now]
        key = "beat" if self.split else self.pattern   # 左ビート中はタップを左のビートの1拍に合わせる
        if len(self._taps) >= 2 and key:
            iv = (self._taps[-1] - self._taps[0]) / (len(self._taps) - 1)
            self.speed = max(0.1, min(8.0, patterns.BY_KEY[key].period / iv))

    # ---- 毎フレーム ----
    def tick(self, dt):
        n = len(config.KEYS)
        pat = [0.0] * n
        if self.shuffle:
            self._shuf_t += dt
            if self._shuf_t >= self.shuffle_sec:
                self._next_random()
        if self.pattern:
            self._pt += dt * self.speed
            k = self.pattern_level / 100.0
            pat = [v * k for v in self._pattern_vals(self.pattern, self._pt, dt, n)]
            if self._prev and self._xf > 0:
                self._prev[1] += dt * self.speed
                old = self._pattern_vals(self._prev[0], self._prev[1], dt, n)
                w = self._xf / self.XFADE           # 前のパターンの割合(1→0)
                pat = [w * o * k + (1 - w) * v for o, v in zip(old, pat)]
                self._xf -= dt
                if self._xf <= 0:
                    self._prev = None
        if self.split:
            # 左は一定のビート、右はパターンを止めて手動(キーボード・XYパッド・MIDI)だけにする
            self._bt += dt * self.speed
            beat = patterns.BY_KEY["beat"](self._bt, dt * self.speed, n)
            k = self.pattern_level / 100.0
            pat = [beat[i] * k if key in config.LEFT_KEYS else 0.0 for i, key in enumerate(config.KEYS)]
        m = self.master / 100.0
        out = []
        for key, pv in zip(config.KEYS, pat):
            v = 100.0 if self.bump else max(pv, self.manual[key])
            out.append(0.0 if self.blackout else self._shape(key, v * m))
        self.out = out
        return out

    def _shape(self, key, v):
        """0〜100 の値を、灯ごとの下限〜上限の範囲に割り付ける。0 のときだけ消す。
        LEDによっては一定より暗くすると急に消えるので、点いている間は下限より下げない。"""
        v = _clip(v)
        if v < 0.05:
            return 0.0
        hi = self.trim[key]
        lo = min(self.floor[key], hi)
        return _clip(lo + (hi - lo) * v / 100.0)

    def snapshot(self):
        return {
            "pattern": self.pattern,
            "pattern_level": self.pattern_level,
            "speed": round(self.speed, 3),
            "master": self.master,
            "pwm_freq": self.pwm_freq,
            "gamma": self.gamma,
            "mirror": self.mirror,
            "split": self.split,
            "shuffle": self.shuffle,
            "shuffle_sec": self.shuffle_sec,
            "shuffle_left": round(max(0.0, self.shuffle_sec - self._shuf_t), 1) if self.shuffle else None,
            "manual": dict(self.manual),
            "trim": dict(self.trim),
            "floor": dict(self.floor),
            "bump": self.bump,
            "blackout": self.blackout,
            "out": {k: round(v, 1) for k, v in zip(config.KEYS, self.out)},
            # XYパッド上を動くパターン(楕円ループ)の現在位置。画面の点を動かすのに使う
            "xy": getattr(patterns.BY_KEY.get(self.pattern), "xy", None) if self.pattern else None,
        }


def _clip(v):
    try:
        return max(0.0, min(100.0, float(v)))
    except (TypeError, ValueError):
        return 0.0
