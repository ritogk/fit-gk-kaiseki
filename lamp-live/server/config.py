"""lamp-live 設定値。can-live / kline-app とは独立したアプリ(ポート 8200)。"""
import os

PORT = int(os.environ.get("LAMP_PORT", "8200"))

# ESP32 (hibeam_live ファーム) のシリアル。未指定なら /dev/cu.usbmodem* を自動検出。
SERIAL_PORT = os.environ.get("HIBEAM_PORT", "")
BAUD = 115200

# 演出の計算・送信レート(Hz)。1回の送信で灯具の数だけ行を送り、ESP の応答も同じ数だけ返る。
# 2灯で 115200bps の約4割に収まる 40Hz を上限にしている(USB CDC 直結なら3灯でも足りる)。
ENGINE_HZ = 40

# 画面への状態配信レート(Hz)
PUSH_HZ = 20

# ESP 側のフェード時間(ms)。
# 演出中: ハイビームは LED 想定(micro-control/CLAUDE.md 系統プラン)のため 40ms。
# 終了時: 安全要件の 300ms に戻す。ハロゲンを繋ぐ場合は RUN_FADE_MS も 300 にすること。
RUN_FADE_MS = int(os.environ.get("LAMP_FADE_MS", "40"))
IDLE_FADE_MS = 300

# 灯具の構成。LAMP_PROFILE で切り替える(既定は hibeam)。
#   key   : ESP32 へ送るコマンドの頭文字
#   label : 画面に出す名前
#   x     : XYパッドと画面上の横位置(0=左端, 1=右端)
# 並び順はパターンの進む順(ウェーブは先頭から流れる)。
# xy_width はXYパッドで1灯が全開になる横幅の半分。この倍の距離で0になる(既定0.5)。
# mirror は左右対称モード用。各灯がどの「位置」に当たるかを並び順に書く。
#   対称モードではパターンを位置の数だけ計算し、同じ位置の左右の灯に同じ値を出す。
PROFILES = {
    # ハイビーム左右(hibeam_live ファーム)
    "hibeam": {"title": "ハイビーム",
               "channels": [("r", "右", 1.0), ("l", "左", 0.0)]},
    # 左リア3灯(rear3_live ファーム)。GPIO4=ウィンカー, GPIO6=テール, GPIO5=バック
    "rear3": {"title": "左リア3灯",
              "channels": [("w", "ウィンカー", 0.0), ("l", "テール", 0.5), ("k", "バック", 1.0)]},
    # リア6灯(rear3_live ファームの6灯版)。2026-12-05 に実機で割り当てを確認。
    #   左: ウィンカー=GPIO6, バック=GPIO5, テール=GPIO4 / 右: ウィンカー=GPIO2, バック=GPIO42, テール=GPIO1
    # 片側の灯は上から LEDテール・ウィンカー・バックの順に縦に並ぶ(2026-12-05 ユーザー確認)。
    # 4つ目の値 y は縦位置(0=上, 1=下)。xy_2d が True の構成では、XYパッドの点に近い灯ほど明るくなる。
    "rear6": {"title": "リア6灯", "xy_width": 1 / 6, "xy_2d": True,
              "mirror": [0, 1, 2, 2, 1, 0],   # 0=テール(上) 1=ウィンカー(中) 2=バック(下)
              "trim": {"k": 40, "K": 40},     # 灯ごとの明るさの上限(%)の既定値。バックはまぶしいので下げる
              "channels": [("l", "左テール", 0.0, 0.0), ("w", "左ウィンカー", 0.0, 0.5), ("k", "左バック", 0.0, 1.0),
                           ("K", "右バック", 1.0, 1.0), ("W", "右ウィンカー", 1.0, 0.5), ("L", "右テール", 1.0, 0.0)]},
}
PROFILE = os.environ.get("LAMP_PROFILE", "hibeam")
if PROFILE not in PROFILES:
    raise SystemExit(f"LAMP_PROFILE は {list(PROFILES)} のどれかにしてください: {PROFILE}")
TITLE = PROFILES[PROFILE]["title"]
CHANNELS = [{"key": c[0], "label": c[1], "x": c[2], "y": c[3] if len(c) > 3 else 0.5}
            for c in PROFILES[PROFILE]["channels"]]
KEYS = [c["key"] for c in CHANNELS]
XY_WIDTH = PROFILES[PROFILE].get("xy_width", 0.5)
XY_2D = PROFILES[PROFILE].get("xy_2d", False)   # True: XYパッドの縦も位置として使う(明るさはマスター)
# XY_2D の構成では、XYパッドを灯の列数×段数の升目に等分し、各灯をその升目の中心に置く。
# PAD_XY は各灯の升目の中心(x=0左〜1右, y=0下〜1上)。画面の升目の線も同じ割り方で描く。
_NX = len({c["x"] for c in CHANNELS}); _NY = len({c["y"] for c in CHANNELS})
PAD_XY = [((0.5 + c["x"] * (_NX - 1)) / _NX, 1 - (0.5 + c["y"] * (_NY - 1)) / _NY) for c in CHANNELS]
FLOOR = {k: float(PROFILES[PROFILE].get("floor", {}).get(k, 0)) for k in KEYS}  # 灯ごとの下限(%)の既定値
TRIM = {k: float(PROFILES[PROFILE].get("trim", {}).get(k, 100)) for k in KEYS}   # 灯ごとの上限(%)の既定値
LEFT_KEYS = {c["key"] for c in CHANNELS if c["x"] < 0.5}   # 左右2列の構成で左側にある灯
MIRROR = PROFILES[PROFILE].get("mirror")   # None なら対称モードなし
