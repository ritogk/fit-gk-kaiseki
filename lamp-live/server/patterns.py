"""演出パターン。各パターンは位相時間 t(秒) と灯具の数 n から、各灯の明るさ(%)のリストを返す。

リストの並びは config.CHANNELS と同じ(ハイビームなら [右, 左])。

t は「速さ」倍率を掛けて積算した時間なので、速さを変えても波が途切れない。
PERIOD は1周期の秒数で、タップテンポで速さを合わせるときの基準になる。
"""
import math
import random

from . import config


def sine01(x):
    return 0.5 - 0.5 * math.cos(2 * math.pi * x)


def ease(x):
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def noise(t, seed):
    return (math.sin(t * 0.31 + seed) * 0.5 + math.sin(t * 0.73 + seed * 2.1) * 0.3
            + math.sin(t * 1.37 + seed * 3.7) * 0.2)


class Pattern:
    key = ""
    label = ""
    period = 1.0
    spatial = False   # True: XYパッドの位置から全灯を決めるため、左右対称モードでも折り返さない

    def reset(self):
        pass

    def __call__(self, t, dt, n):
        raise NotImplementedError


def pos(i, n):
    """i 番目の灯の並び位置(0〜1)。"""
    return i / (n - 1) if n > 1 else 0.0


class Breathe(Pattern):
    key, label, period = "breathe", "呼吸", 4.0

    def __call__(self, t, dt, n):
        return [100 * sine01(t / self.period)] * n


class Alt(Pattern):
    key, label, period = "alt", "交互", 3.0

    def __call__(self, t, dt, n):
        v = sine01(t / self.period)
        return [100 * (v if i % 2 == 0 else 1 - v) for i in range(n)]


class Wave(Pattern):
    key, label, period = "wave", "ウェーブ", 2.5

    def __call__(self, t, dt, n):
        p = t / self.period
        return [100 * sine01(p - 0.5 / n * i) for i in range(n)]


class FastWave(Pattern):
    key, label, period = "fastwave", "高速ウェーブ", 0.9

    def __call__(self, t, dt, n):
        p = t / self.period
        return [100 * sine01(p - 0.6 / n * i) ** 1.5 for i in range(n)]


class Flow(Pattern):
    """点き始めをゆるやかにした流れる波。先頭の灯から順に、重なりながら流れる。"""
    key, label, period = "flow", "なめらか波", 1.2
    WIDTH, PEAK, STEP = 0.9, 0.6, 0.2   # 光っている割合 / そのうち点く側の割合 / 灯ごとのずれ

    def __call__(self, t, dt, n):
        out = []
        for i in range(n):
            u = ((t / self.period - self.STEP * i) % 1) / self.WIDTH
            if u >= 1:
                v = 0.0
            elif u < self.PEAK:
                v = ((1 - math.cos(math.pi * u / self.PEAK)) / 2) ** 2
            else:
                v = (1 + math.cos(math.pi * (u - self.PEAK) / (1 - self.PEAK))) / 2
            out.append(100 * v)
        return out


class Heartbeat(Pattern):
    key, label, period = "heartbeat", "鼓動", 1.2

    def __call__(self, t, dt, n):
        p = t % self.period
        v = 0.0
        for c, w in ((0.0, 0.08), (0.25, 0.10)):
            v = max(v, math.exp(-((p - c - 0.08) ** 2) / (2 * w * w / 4)))
        return [100 * v] * n


class PingPong(Pattern):
    key, label, period = "pingpong", "ピンポン", 1.6

    def __call__(self, t, dt, n):
        p = (t % self.period) / self.period
        x = 1 - abs(2 * p - 1)
        return [100 * max(0.0, 1 - abs(x - pos(i, n)) * max(1, n - 1)) ** 2 for i in range(n)]


class Strobe(Pattern):
    key, label, period = "strobe", "ストロボ", 0.25

    def __call__(self, t, dt, n):
        return [100.0 if (t % self.period) < self.period * 0.3 else 0.0] * n


class Flicker(Pattern):
    key, label, period = "flicker", "ゆらぎ", 1.0

    def reset(self):
        self.v = []

    def __call__(self, t, dt, n):
        if len(self.v) != n:
            self.v = [60.0] * n
        k = min(1.0, dt * 10)
        for i in range(n):
            self.v[i] += (random.uniform(35, 95) - self.v[i]) * k
        return list(self.v)


class Sparkle(Pattern):
    key, label, period = "sparkle", "きらめき", 1.0

    def reset(self):
        self.v = []

    def __call__(self, t, dt, n):
        if len(self.v) != n:
            self.v = [0.0] * n
        for i in range(n):
            self.v[i] *= 0.88 ** (dt * 40)
            if random.random() < 1.6 * dt:
                self.v[i] = 100.0
        return list(self.v)


class Creature(Pattern):
    """灯を目に見立てた生き物。不規則な呼吸、まばたき、きょろきょろ、ため息。"""
    key, label, period = "creature", "いきもの", 4.5

    def reset(self):
        self.phase = 0.0
        self.per = 4.5
        self.deep = 1.0
        self.blink_at = 2.0
        self.blink_t = None
        self.blink_double = False
        self.gaze = 0.0
        self.gaze_target = 0.0
        self.gaze_at = 4.0

    def breath(self):
        p = self.phase
        if p < 0.35:
            return ease(p / 0.35)
        if p < 0.85:
            return 1 - ease((p - 0.35) / 0.5)
        return 0.0

    def __call__(self, t, dt, n):
        self.phase += dt / self.per
        if self.phase >= 1:
            self.phase -= 1
            sigh = random.random() < 0.15
            self.per = random.uniform(6.5, 8.0) if sigh else random.uniform(3.5, 5.0)
            self.deep = 1.35 if sigh else random.uniform(0.8, 1.05)
        lo = 22 + 6 * noise(t, 1.0)
        v = lo + (55 + 8 * noise(t, 5.0)) * self.deep * self.breath()

        if self.blink_t is None and t >= self.blink_at:
            self.blink_t = t
            self.blink_double = random.random() < 0.25
        k = 1.0
        if self.blink_t is not None:
            bt = t - self.blink_t
            if bt < (0.55 if self.blink_double else 0.3):
                c = bt % 0.3
                k = 1 - (ease(c / 0.07) if c < 0.07 else 1 - ease((c - 0.07) / 0.2))
                k = 0.05 + 0.95 * k
            else:
                self.blink_t = None
                self.blink_at = t + random.uniform(2.5, 7.0)

        if t >= self.gaze_at:
            if self.gaze_target != 0:
                self.gaze_target = 0.0
                self.gaze_at = t + random.uniform(3.0, 8.0)
            else:
                self.gaze_target = random.choice((-1, 1)) * random.uniform(0.5, 1.0)
                self.gaze_at = t + random.uniform(1.0, 2.5)
        self.gaze += (self.gaze_target - self.gaze) * min(1.0, dt * 4)

        # 視線が向いた側の灯を明るくする(先頭の灯が +1 側、末尾が −1 側)
        return [v * k * (1 + 0.45 * self.gaze * (1 - 2 * pos(i, n))) + 2 * noise(t * 3, 11.0 + 12.0 * i)
                for i in range(n)]


class Null2(Pattern):
    """鏡の膜がぬるぬる波打つような動き。

    3つの動きを重ねる。(1) 粘りのある遅いうねりが灯から灯へ流れる。
    (2) 数秒おきに低音で膜が叩かれたように、全体がぶるっと震えて収まる。
    (3) まれに一瞬だけ全部が沈み(null)、ゆっくり戻る。
    """
    key, label, period = "null2", "ヌルヌル", 4.0

    def reset(self):
        self.hit_t = None      # 直近の震えが始まった時刻
        self.hit_at = 2.0      # 次に震える時刻
        self.hit_amp = 0.0
        self.null_t = None     # 直近の沈み込みが始まった時刻
        self.null_at = 9.0

    def __call__(self, t, dt, n):
        if t >= self.hit_at:
            self.hit_t, self.hit_amp = t, random.uniform(18, 34)
            self.hit_at = t + random.uniform(2.5, 6.0)
        if t >= self.null_at:
            self.null_t = t
            self.null_at = t + random.uniform(9.0, 18.0)
        # 沈み込み: 0.12秒で落ち、1.4秒かけて戻る
        dip = 1.0
        if self.null_t is not None:
            a = t - self.null_t
            dip = 1 - ease(a / 0.12) if a < 0.12 else ease((a - 0.12) / 1.4)
        out = []
        for i in range(n):
            q = pos(i, n)
            # 周期の合わない波を重ね、同じ形が繰り返さないうねりにする
            flow = (0.50 * math.sin(2 * math.pi * (t / self.period - 0.30 * q))
                    + 0.30 * math.sin(2 * math.pi * (t / (self.period * 0.62) - 0.47 * q) + 1.3)
                    + 0.20 * math.sin(2 * math.pi * (t / (self.period * 1.71) + 0.21 * q) + 4.1))
            v = 46 + 34 * flow
            if self.hit_t is not None:
                a = t - self.hit_t
                # 約6Hzの震えが灯ごとに少し遅れて伝わり、1秒ほどで収まる
                v += self.hit_amp * math.exp(-3.5 * a) * math.sin(2 * math.pi * 6.0 * a - 2.2 * q)
            out.append(max(0.0, min(100.0, v * dip)))
        return out


def xy_to_out(x, y):
    """XYパッドと同じ変換。x=0左〜1右, y=0下〜1上。
    通常の構成: 横は配分、縦は明るさ。灯の横位置は config.CHANNELS の x。
    XY_2D の構成: 点と灯の升目の中心(config.PAD_XY)との距離で決める。
      xy_width を升目の高さの半分にしておくと、升目の中では全開、隣の升目の中心で0になる。"""
    h = config.XY_WIDTH
    clip = lambda d: max(0.0, min(1.0, (2 * h - d) / h))
    if config.XY_2D:
        return [100 * clip(math.hypot(x - px, y - py)) for px, py in config.PAD_XY]
    return [100 * y * clip(abs(x - c["x"])) for c in config.CHANNELS]


class Orbit(Pattern):
    """XYパッドの端いっぱいの楕円を、点が自動でぐるぐる回る。"""
    key, label, period = "orbit", "楕円ループ", 2.0
    spatial = True

    def reset(self):
        self.xy = (0.5, 0.5)

    def __call__(self, t, dt, n):
        a = 2 * math.pi * t / self.period
        c, s = math.cos(a), math.sin(a)
        if config.XY_2D:
            # 升目の中心を結ぶ角の丸い四角を回り、全灯の升目を順に通る
            c, s = math.copysign(abs(c) ** 0.4, c), math.copysign(abs(s) ** 0.4, s)
            xs = [p[0] for p in config.PAD_XY]; ys = [p[1] for p in config.PAD_XY]
            x = min(xs) + (max(xs) - min(xs)) * (0.5 + 0.5 * c)
            y = min(ys) + (max(ys) - min(ys)) * (0.5 + 0.5 * s)
        else:
            x, y = 0.5 + 0.5 * c, 0.5 + 0.5 * s
        self.xy = (x, y)
        return xy_to_out(x, y)


# ---- なめらかな鼓動の系統 ----
def pulse(x, tau, rise=0.14):
    """鼓動1拍の形。rise 秒でなめらかに立ち上がり、tau 秒の指数で尾を引いて消える(0〜1)。"""
    if x < 0:
        return 0.0
    return ease(x / rise) * math.exp(-max(0.0, x - rise) / tau)


def lubdub(p, gap=0.3, second=0.65, tau=0.2):
    """ドクン(強)・ドクン(弱)の2拍。p は拍の頭からの秒数。"""
    return min(1.0, pulse(p, tau) + second * pulse(p - gap, tau * 1.3))


class CalmBeat(Pattern):
    """安静時の心拍(60bpm)。真っ暗にはせず、底の明るさの上でゆったり脈打つ。"""
    key, label, period = "calmbeat", "やすらぎ鼓動", 1.0

    def __call__(self, t, dt, n):
        v = 0.12 + 0.88 * lubdub(t % self.period, tau=0.22)
        return [100 * v] * n


class BreathBeat(Pattern):
    """寝息のようなゆっくりした明暗に、小さな鼓動が重なる。"""
    key, label, period = "breathbeat", "寝息と鼓動", 1.1

    def __call__(self, t, dt, n):
        breath = sine01(t / 5.5)                       # 5.5秒で1呼吸
        beat = lubdub(t % self.period, second=0.5, tau=0.2)
        v = 0.08 + 0.42 * breath + 0.5 * beat * (0.5 + 0.5 * breath)
        return [100 * min(1.0, v)] * n


class RippleBeat(Pattern):
    """鼓動が並びの中央から外側へ波紋のように広がる。外側ほど遅れて弱くなる。"""
    key, label, period = "ripplebeat", "鼓動の波紋", 1.2

    def __call__(self, t, dt, n):
        out = []
        for i in range(n):
            d = abs(pos(i, n) - 0.5) * 2                # 中央0〜端1
            p = (t - 0.18 * d) % self.period
            out.append(100 * (0.06 + 0.94 * (1 - 0.35 * d) * lubdub(p, tau=0.2)))
        return out


class FlowBeat(Pattern):
    """1拍ごとに光が並びの端から端へ流れる。血が流れていくような動き。"""
    key, label, period = "flowbeat", "鼓動の流れ", 1.3

    def __call__(self, t, dt, n):
        return [100 * (0.05 + 0.95 * lubdub((t - 0.32 * pos(i, n)) % self.period, tau=0.24)) for i in range(n)]


class RisingBeat(Pattern):
    """鼓動が高鳴る。約20秒かけて60→150bpmへ速く明るくなり、また落ち着く。"""
    key, label, period = "risingbeat", "高鳴り", 20.0

    def reset(self):
        self.ph = 0.0       # 拍の位相(1で1拍)
        self.prev = 0.0

    def __call__(self, t, dt, n):
        k = sine01(t / self.period)                    # 0=安静 1=最高潮
        bpm = 60 + 90 * k
        self.ph += dt * bpm / 60
        beat_len = 60 / bpm
        p = (self.ph % 1) * beat_len
        gap, tau = min(0.3, 0.4 * beat_len), 0.12 + 0.1 * (1 - k)
        # 速いと前の拍の尾が残るので、前の拍の分も足して継ぎ目をなくす
        b = min(1.0, lubdub(p, gap=gap, tau=tau) + lubdub(p + beat_len, gap=gap, tau=tau))
        v = (0.1 + 0.15 * k) + (0.55 + 0.2 * k) * b
        return [100 * min(1.0, v)] * n


# ---- 鼓動の波紋を左右別々に動かす系統 ----
class RippleLR(Pattern):
    """鼓動の波紋の左右独立版の土台。灯ごとに (左右, 中央からの距離, 上下) を求め、side_beat で値を決める。"""
    spatial = True      # 左右対称モードでも折り返さず、全灯を個別に計算する
    period = 1.2

    def lamps(self, n):
        ch = config.CHANNELS
        if len(ch) != n:
            return [(0 if i < n / 2 else 1, 0.0, 0.5) for i in range(n)]
        return [(0 if c["x"] < 0.5 else 1, abs(c["y"] - 0.5) * 2, c["y"]) for c in ch]

    def ripple(self, p, d, amp=1.0):
        """拍の頭から p 秒たった時点の、中央から距離 d の灯の明るさ(%)。"""
        return 100 * (0.06 + 0.94 * amp * (1 - 0.35 * d) * lubdub((p - 0.18 * d) % self.period, tau=0.2))

    def __call__(self, t, dt, n):
        return [self.side_beat(t, side, d, y) for side, d, y in self.lamps(n)]


class RippleAlt(RippleLR):
    key, label = "ripple_alt", "波紋 左右かけあい"

    def side_beat(self, t, side, d, y):     # 右は半拍遅れて打つ
        return self.ripple(t - side * self.period / 2, d)


class RippleEcho(RippleLR):
    key, label = "ripple_echo", "波紋 こだま"

    def side_beat(self, t, side, d, y):     # 右は左の0.22秒後に、6割の強さで返す
        return self.ripple(t - side * 0.22, d, 1.0 if side == 0 else 0.6)


class RippleDrift(RippleLR):
    key, label = "ripple_drift", "波紋 すれちがい"

    def side_beat(self, t, side, d, y):     # 右だけ8%遅い心拍。約15秒でそろい、またずれる
        return self.ripple(t / (1.0 + 0.08 * side), d)


class RippleSway(RippleLR):
    key, label = "ripple_sway", "波紋 ゆりかご"

    def side_beat(self, t, side, d, y):     # 同じ拍で打ち、強さだけが6秒周期で左右を行き来する
        w = sine01(t / 6.0 + 0.5 * side)
        return self.ripple(t, d, 0.25 + 0.75 * w)


class RippleTwist(RippleLR):
    key, label = "ripple_twist", "波紋 ねじれ"

    def side_beat(self, t, side, d, y):     # 左は上から下へ、右は下から上へ流れる
        return self.ripple(t, 2 * (y if side == 0 else 1 - y) / 1.0 * 0.9)


class Chaos(Pattern):
    """はちゃめちゃだけどノれる。128bpmの16分の升目で、左右の灯をばらばらに叩く。
    1小節ぶんの打ち方を無作為に作って2回くり返し、少し変えてまた2回、と続けるのでリズムが残る。
    1・3拍目はキック(両側の何灯か)、2・4拍目はスネア(片側まるごと)、裏はハイハット(1灯)。
    4小節ごとの最後の1拍はフィルで、灯を順に駆け抜けて次の小節頭で全灯が光る。"""
    key, label, period = "chaos", "はちゃめちゃ", 60 / 128   # period=1拍。タップで拍に合わせられる
    spatial = True      # 左右対称モードでも左右を別々に光らせる

    def reset(self):
        self.lv = []
        self.tau = []
        self.step = -1
        self.bar = None
        self.bar_no = -1

    def make_bar(self, n, old=None):
        r = random.random
        bar = []
        for st in range(16):
            if old and r() < 0.6:                       # 6割はそのまま残して、くり返し感を出す
                bar.append(old[st])
                continue
            hits = []
            if st in (0, 8) or (st % 4 == 0 and r() < 0.2):     # キック
                hits = [(i, 1.0, 0.16) for i in random.sample(range(n), random.randint(2, max(2, n)))]
            elif st in (4, 12):                                  # スネア: 片側まるごと
                side = range(n // 2) if r() < 0.5 else range(n // 2, n)
                hits = [(i, 1.0, 0.12) for i in side]
            elif r() < 0.55:                                     # ハイハット: 1灯
                hits = [(random.randrange(n), 0.45 + 0.4 * r(), 0.06)]
                if r() < 0.25:                                   # ときどき反対側にも
                    hits.append((n - 1 - hits[0][0], 0.35, 0.06))
            bar.append(hits)
        return bar

    def fill(self, n, k):
        """4小節目の最後の1拍(16分4つ)。灯を順に2つずつ駆け抜ける。"""
        order = list(range(n)) if self.bar_no % 8 == 3 else list(range(n))[::-1]
        return [(order[(2 * k + j) % n], 0.9, 0.07) for j in range(2)]

    def __call__(self, t, dt, n):
        if len(self.lv) != n:
            self.lv, self.tau = [0.0] * n, [0.1] * n
        step = int(t / (self.period / 4))
        while self.step < step:                          # 取りこぼした16分も順に処理する
            self.step += 1
            st, bar_no = self.step % 16, self.step // 16
            if bar_no != self.bar_no:
                if self.bar is None or bar_no % 2 == 0:
                    self.bar = self.make_bar(n, self.bar)
                self.bar_no = bar_no
                if bar_no % 4 == 0 and bar_no > 0:       # フィルのあとの小節頭は全灯
                    for i in range(n):
                        self.lv[i], self.tau[i] = 1.0, 0.25
            hits = self.fill(n, st - 12) if bar_no % 4 == 3 and st >= 12 else self.bar[st]
            for i, a, tau in hits:
                if a >= self.lv[i]:
                    self.lv[i], self.tau[i] = a, tau
        for i in range(n):
            self.lv[i] *= math.exp(-dt / self.tau[i])
        return [100 * v for v in self.lv]


class FlowSeq(RippleLR):
    """ふわっと流れる光の組曲。1回の流れを period 秒とし、8回で1巡する。
    左↑右↓を2回 → 左↓右↑を2回 → 両側↑を2回 → 両側↓を2回、をくり返す。"""
    key, label, period = "flowseq", "ふわっと流れ", 1.3
    # (左の向き, 右の向き)。+1=↑(下から上) -1=↓(上から下)
    SEQ = [(+1, -1)] * 2 + [(-1, +1)] * 2 + [(+1, +1)] * 2 + [(-1, -1)] * 2
    SIGMA = 0.3     # 光の帯の太さ(上下の並び全体を1とした幅)

    def __call__(self, t, dt, n):
        k = int(t // self.period)
        dirs = self.SEQ[k % len(self.SEQ)]
        prog = -0.9 + 2.8 * ease((t % self.period) / self.period)   # 帯の中心。端の外から入って反対の外へ抜ける
        out = []
        for side, d, y in self.lamps(n):
            u = 1 - y if dirs[side] > 0 else y                 # 流れの起点(0)から見た位置。↑なら下のバックが起点
            v = math.exp(-((prog - u) ** 2) / (2 * self.SIGMA ** 2))
            out.append(100 * (0.04 + 0.96 * v))
        return out


class Beat(Pattern):
    """一定のリズムを刻む4つ打ち(120bpm)。拍ごとに縦の列全体が脈打ち、裏拍でテールだけが軽く光る。
    左ビート・右演奏モードの左側で使う。"""
    key, label, period = "beat", "ビート", 0.5    # period=1拍

    def __call__(self, t, dt, n):
        p = t % self.period
        kick = pulse(p, 0.12, rise=0.03)
        off = pulse((t + self.period / 2) % self.period, 0.07, rise=0.03)
        out = []
        for side, d, y in RippleLR.lamps(self, n):
            row_k = 1.0 - 0.25 * (1 - y)           # キックは下(バック)ほど強い
            row_o = 1.0 - y                         # 裏拍は上(テール)だけ
            out.append(100 * min(1.0, 0.05 + 0.95 * row_k * kick + 0.45 * row_o * off))
        return out


ALL = [Breathe(), Alt(), Wave(), FastWave(), Heartbeat(), PingPong(),
       Strobe(), Flicker(), Sparkle(), Creature(), Orbit(), Flow(), Null2(),
       CalmBeat(), BreathBeat(), RippleBeat(), FlowBeat(), RisingBeat(),
       RippleAlt(), RippleEcho(), RippleDrift(), RippleSway(), RippleTwist(), Chaos(), FlowSeq(), Beat()]
BY_KEY = {p.key: p for p in ALL}
for _p in ALL:
    _p.reset()
