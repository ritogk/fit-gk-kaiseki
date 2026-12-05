// リア6灯(左右3灯ずつ) ライブ調光 (D4184 x6, GND側制御)
//   左: GPIO6 = ウィンカー / GPIO5 = バックランプ / GPIO4 = LEDテール
//   右: GPIO1 = ウィンカー / GPIO42 = バックランプ / GPIO2 = LEDテール
// 入力2系統: USBシリアル(115200) と Web画面(WiFi SoftAP "FIT-LAMP" + WebSocket)。後勝ち。
//
// シリアル/WebSocket のコマンド(Enterで確定):
//   w<0-100>  ウィンカーの明るさ   例: w100
//   k<0-100>  バックランプの明るさ 例: k50
//   l<0-100>  テールの明るさ       例: l30   (lamp-live の「左」スライダーと互換)
//   W/K/L<0-100>  右のウィンカー/バック/テール(大文字)
//   a<0-100>  6灯同時
//   z<0|1>    左右ウィンカー点滅 (1=約85回/分で点滅, 明るさは w/W の値)
//   t<ms>     フェード時間        g<値> ガンマ     f<Hz> PWM周波数(50-19000)
//   0         全消灯
// 安全: HW-039用のENピンは無い。起動時は6本ともLOW(=消灯)。

#include <Arduino.h>
#include <WiFi.h>
#include <WebServer.h>
#include <WebSocketsServer.h>

const char* AP_SSID = "FIT-LAMP";
const char* AP_PASS = "naa6ozrpy3";
uint32_t pwmFreq = 141;
const uint8_t PWM_RES = 12;
float gammaV = 2.2f;
uint32_t rampMs = 300;
bool blink = false;
const uint32_t BLINK_MS = 353;   // 約85回/分 (半周期)

struct Ch { char key; int pin; float target; float cur; };
const int NCH = 6;
// 2026-12-05 に実機で点灯して確認した割り当て(5 と 2 は残りから推定)
Ch ch[NCH] = { {'w', 6, 0, 0}, {'k', 5, 0, 0}, {'l', 4, 0, 0},     // 左
               {'W', 1, 0, 0}, {'K', 42, 0, 0}, {'L', 2, 0, 0} };  // 右

WebServer http(80);
WebSocketsServer ws(81);
bool dirty = true;

const char PAGE[] PROGMEM = R"HTML(
<!doctype html><html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>リア6灯</title>
<style>body{margin:0;background:#f8f9fa;font-family:system-ui,sans-serif}main{max-width:640px;margin:0 auto;padding:16px}
.card{background:#fff;border:1px solid #dee2e6;border-radius:12px;padding:16px;margin-bottom:12px}
.row{display:flex;align-items:center;gap:12px}.name{width:6em;font-weight:600}.val{width:3.5em;text-align:right;font-size:20px}
input[type=range]{flex:1;height:40px}button{font-size:18px;padding:12px;border-radius:10px;width:100%}
#off{background:#c92a2a;color:#fff;border:none;font-weight:700}</style></head><body><main>
<h2>リア6灯</h2>
<div class="card">
<div class="row"><span class="name">テール</span><input id="l" type="range" min="0" max="100" step="1" value="0"><span class="val" id="lv">0</span></div>
<div class="row"><span class="name">バック</span><input id="k" type="range" min="0" max="100" step="1" value="0"><span class="val" id="kv">0</span></div>
<div class="row"><span class="name">ウィンカー</span><input id="w" type="range" min="0" max="100" step="1" value="0"><span class="val" id="wv">0</span></div>
<div class="row"><span class="name">右テール</span><input id="L" type="range" min="0" max="100" step="1" value="0"><span class="val" id="Lv">0</span></div>
<div class="row"><span class="name">右バック</span><input id="K" type="range" min="0" max="100" step="1" value="0"><span class="val" id="Kv">0</span></div>
<div class="row"><span class="name">右ウィンカー</span><input id="W" type="range" min="0" max="100" step="1" value="0"><span class="val" id="Wv">0</span></div>
<div class="row"><label><input id="z" type="checkbox"> 左右ウィンカー点滅</label></div>
</div>
<button id="off">全消灯</button><p id="st">接続中…</p>
<script>
const $=id=>document.getElementById(id);let ws,drag={};
function conn(){ws=new WebSocket('ws://'+location.hostname+':81/');
ws.onopen=()=>$('st').textContent='接続済み';ws.onclose=()=>{$('st').textContent='再接続中…';setTimeout(conn,1000)};
ws.onmessage=e=>{const p=e.data.split(' ');if(p[0]!=='S')return;const v={w:+p[1],k:+p[2],l:+p[3],W:+p[4],K:+p[5],L:+p[6]};
for(const c in v){if(!drag[c])$(c).value=v[c];$(c+'v').textContent=Math.round(v[c])}$('z').checked=p[7]==='1'}}
for(const c of ['w','k','l','W','K','L']){const el=$(c);el.oninput=()=>{drag[c]=1;ws.send(c+el.value);$(c+'v').textContent=el.value};el.onchange=()=>drag[c]=0}
$('z').onchange=()=>ws.send('z'+($('z').checked?1:0));$('off').onclick=()=>ws.send('0');conn();
</script></main></body></html>
)HTML";

uint32_t toDuty(float pct) {
  if (pct <= 0) return 0;
  float d = powf(pct / 100.0f, gammaV) * 4095.0f;
  return (uint32_t)(min(d, 4095.0f) + 0.5f);
}

void setTarget(int i, float v) { ch[i].target = constrain(v, 0.0f, 100.0f); dirty = true; }

void printState() {
  Serial.printf("左 ウィンカー=%.1f%% バック=%.1f%% テール=%.1f%% / 右 ウィンカー=%.1f%% バック=%.1f%% テール=%.1f%% 点滅=%d fade=%ums gamma=%.2f freq=%uHz\n",
                ch[0].target, ch[1].target, ch[2].target, ch[3].target, ch[4].target, ch[5].target,
                blink, rampMs, gammaV, pwmFreq);
}

void handleCmd(String s) {
  s.trim();
  if (s.length() == 0) return;
  char c = s.charAt(0);
  float v = s.substring(1).toFloat();
  if (s == "0") { for (int i = 0; i < NCH; i++) setTarget(i, 0); blink = false; return; }
  for (int i = 0; i < NCH; i++) if (c == ch[i].key) { setTarget(i, v); return; }
  if (c == 'a')      { for (int i = 0; i < NCH; i++) setTarget(i, v); }
  else if (c == 'z') { blink = v >= 0.5f; dirty = true; }
  else if (c == 't') { rampMs = constrain((int)v, 0, 10000); dirty = true; }
  else if (c == 'g') { if (v >= 0.3f && v <= 3.0f) gammaV = v; }
  else if (c == 'f') {
    uint32_t f = (uint32_t)v;
    if (f >= 50 && f <= 19000) { pwmFreq = f; for (auto &k : ch) ledcChangeFrequency(k.pin, pwmFreq, PWM_RES); }
  }
}

void onWs(uint8_t num, WStype_t type, uint8_t* payload, size_t len) {
  if (type == WStype_CONNECTED) dirty = true;
  else if (type == WStype_TEXT) handleCmd(String((char*)payload, len));
}

void setup() {
  for (auto &k : ch) { pinMode(k.pin, OUTPUT); digitalWrite(k.pin, LOW); }
  Serial.begin(115200);
  for (auto &k : ch) { ledcAttach(k.pin, pwmFreq, PWM_RES); ledcWrite(k.pin, 0); }
  WiFi.mode(WIFI_AP);
  WiFi.softAP(AP_SSID, AP_PASS);
  WiFi.setSleep(false);
  http.on("/", []() { http.send_P(200, "text/html; charset=utf-8", PAGE); });
  http.begin();
  ws.begin();
  ws.onEvent(onWs);
  Serial.printf("rear3_live ready. WiFi:%s  http://%s/\n", AP_SSID, WiFi.softAPIP().toString().c_str());
  printState();
}

void loop() {
  static String buf;
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') { if (buf.length()) { handleCmd(buf); printState(); } buf = ""; }
    else buf += c;
  }
  http.handleClient();
  ws.loop();

  static uint32_t last = millis();
  uint32_t now = millis();
  float dt = (float)(now - last);
  last = now;
  bool blinkOff = blink && ((now / BLINK_MS) % 2 == 1);
  for (int i = 0; i < NCH; i++) {
    Ch &k = ch[i];
    float step = (rampMs == 0) ? 100.0f : 100.0f * dt / rampMs;
    if (k.cur < k.target)      k.cur = min(k.target, k.cur + step);
    else if (k.cur > k.target) k.cur = max(k.target, k.cur - step * 2);
    float out = ((i == 0 || i == 3) && blink) ? (blinkOff ? 0 : k.target) : k.cur;   // 点滅はフェードなしで切り替える
    ledcWrite(k.pin, toDuty(out));
  }

  static uint32_t lastTx = 0;
  if (dirty && now - lastTx >= 30) {
    char m[96];
    snprintf(m, sizeof(m), "S %.1f %.1f %.1f %.1f %.1f %.1f %d", ch[0].target, ch[1].target, ch[2].target,
             ch[3].target, ch[4].target, ch[5].target, blink ? 1 : 0);
    ws.broadcastTXT(m);
    dirty = false; lastTx = now;
  }
  delay(1);
}
