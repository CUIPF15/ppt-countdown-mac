"""局域网手机遥控 & 场控提词 HTTP 服务器 + 零依赖标准 QR 码生成模块。"""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap


# ==================== 零依赖 ISO/IEC 18004 QR Code 生成器 (V1~V4 Level L) ====================

_VERSION_SPECS = [
    (1, 21, 19, 7, 0),
    (2, 25, 34, 10, 18),
    (3, 29, 55, 15, 22),
    (4, 33, 80, 20, 26),
]


def _gf_mul(a: int, b: int) -> int:
    res = 0
    for _ in range(8):
        if b & 1:
            res ^= a
        hi = a & 0x80
        a = (a << 1) & 0xFF
        if hi:
            a ^= 0x1D
        b >>= 1
    return res


def _compute_rs(data: list[int], ec_len: int) -> list[int]:
    gen = [0] * ec_len
    gen[-1] = 1
    root = 1
    for _ in range(ec_len):
        for j in range(ec_len):
            gen[j] = _gf_mul(gen[j], root)
            if j + 1 < ec_len:
                gen[j] ^= gen[j + 1]
        root = _gf_mul(root, 2)

    rem = [0] * ec_len
    for b in data:
        factor = b ^ rem[0]
        rem = rem[1:] + [0]
        for j in range(ec_len):
            rem[j] ^= _gf_mul(gen[j], factor)
    return rem


def encode_qr_matrix(text: str) -> list[list[bool]]:
    """将 URL 编码为标准二维码布尔矩阵。"""
    raw = text.encode("utf-8")[:78]
    spec = _VERSION_SPECS[-1]
    for item in _VERSION_SPECS:
        if len(raw) <= item[2] - 2:
            spec = item
            break
    _, size, data_cws, ec_cws, align_pos = spec

    bits: list[int] = []

    def append_bits(val: int, length: int) -> None:
        for i in range(length - 1, -1, -1):
            bits.append((val >> i) & 1)

    append_bits(0x4, 4)  # Byte 模式
    append_bits(len(raw), 8)
    for b in raw:
        append_bits(b, 8)
    term = min(4, data_cws * 8 - len(bits))
    append_bits(0, term)
    while len(bits) % 8 != 0:
        bits.append(0)

    cws: list[int] = []
    for i in range(0, len(bits), 8):
        val = 0
        for k in range(8):
            val = (val << 1) | bits[i + k]
        cws.append(val)
    pads = [0xEC, 0x11]
    p_idx = 0
    while len(cws) < data_cws:
        cws.append(pads[p_idx])
        p_idx = 1 - p_idx

    all_bytes = cws + _compute_rs(cws, ec_cws)
    modules = [[False] * size for _ in range(size)]
    is_func = [[False] * size for _ in range(size)]

    def set_func(x: int, y: int, val: bool) -> None:
        if 0 <= x < size and 0 <= y < size:
            modules[y][x] = val
            is_func[y][x] = True

    def draw_finder(sx: int, sy: int) -> None:
        for dy in range(-1, 8):
            for dx in range(-1, 8):
                dark = (0 <= dx <= 6 and 0 <= dy <= 6) and (
                    dx in (0, 6) or dy in (0, 6) or (2 <= dx <= 4 and 2 <= dy <= 4)
                )
                set_func(sx + dx, sy + dy, dark)

    draw_finder(0, 0)
    draw_finder(size - 7, 0)
    draw_finder(0, size - 7)

    for i in range(8, size - 8):
        set_func(i, 6, i % 2 == 0)
        set_func(6, i, i % 2 == 0)

    if align_pos > 0:
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                set_func(align_pos + dx, align_pos + dy, max(abs(dx), abs(dy)) != 1)

    set_func(8, size - 8, True)

    for i in range(9):
        if i != 6:
            is_func[8][i] = True
            is_func[i][8] = True
    for i in range(size - 8, size):
        is_func[8][i] = True
        is_func[i][8] = True

    bit_pos = 0
    total_bits = len(all_bytes) * 8
    right = size - 1
    while right >= 1:
        if right == 6:
            right = 5
        upward = ((right + 1) & 2) == 0
        for vert in range(size):
            y = (size - 1 - vert) if upward else vert
            for j in range(2):
                x = right - j
                if not is_func[y][x]:
                    bit = False
                    if bit_pos < total_bits:
                        bit = bool((all_bytes[bit_pos >> 3] >> (7 - (bit_pos & 7))) & 1)
                        bit_pos += 1
                    modules[y][x] = bit
        right -= 2

    # 应用标准掩码 0 并写入 Level L + Mask 0 格式信息 (0x77C4)
    for y in range(size):
        for x in range(size):
            if not is_func[y][x] and (x + y) % 2 == 0:
                modules[y][x] = not modules[y][x]

    fmt = 0x77C4
    xs1 = [0, 1, 2, 3, 4, 5, 7, 8, 8, 8, 8, 8, 8, 8, 8]
    ys1 = [8, 8, 8, 8, 8, 8, 8, 8, 7, 5, 4, 3, 2, 1, 0]
    for i in range(15):
        modules[ys1[i]][xs1[i]] = bool((fmt >> (14 - i)) & 1)
    for i in range(7):
        modules[size - 1 - i][8] = bool((fmt >> (14 - i)) & 1)
    for i in range(7, 15):
        modules[8][size - 15 + i] = bool((fmt >> (14 - i)) & 1)

    return modules


def render_qr_pixmap(text: str, pixel_size: int = 160) -> QPixmap:
    """将 URL 渲染为清晰锐利的 QPixmap 二维码。"""
    matrix = encode_qr_matrix(text)
    n = len(matrix)
    quiet = 4
    total = n + quiet * 2
    scale = max(2, pixel_size // total)
    img_size = total * scale

    img = QImage(img_size, img_size, QImage.Format_RGB32)
    img.fill(Qt.white)
    painter = QPainter(img)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#000000"))
    for y in range(n):
        for x in range(n):
            if matrix[y][x]:
                painter.drawRect((x + quiet) * scale, (y + quiet) * scale, scale, scale)
    painter.end()
    return QPixmap.fromImage(img)


# ==================== 局域网 IP 识别（适配 macOS Wi-Fi / 热点） ====================

def get_local_ipv4_list() -> list[str]:
    """获取本机可用的局域网 IPv4 地址，优先排列手机热点与 Wi-Fi 常见网段。"""
    candidates: list[tuple[int, str]] = []

    def _add_ip(ip: str, bonus: int = 0) -> None:
        if not ip or ip.startswith(("127.", "169.254.", "198.18.", "100.")):
            return
        score = bonus
        if ip.startswith(("172.20.10.", "192.168.43.", "192.168.137.")):
            score += 100
        elif ip.startswith("192.168."):
            score += 70
        elif ip.startswith("10."):
            score += 50
        candidates.append((score, ip))

    # macOS 优先用 ipconfig getifaddr en0 / en1 精准获取 Wi-Fi/有线 IP
    if sys.platform == "darwin":
        for idx, iface in enumerate(("en0", "en1", "en2", "en3", "bridge100")):
            try:
                res = subprocess.run(
                    ["ipconfig", "getifaddr", iface],
                    capture_output=True,
                    text=True,
                    timeout=1.0,
                )
                ip = res.stdout.strip()
                if ip:
                    _add_ip(ip, bonus=30 - idx * 5)
            except Exception:
                pass

    # 通用 UDP 探测法获取当前默认出口局域网 IP
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        _add_ip(s.getsockname()[0], bonus=20)
        s.close()
    except Exception:
        pass

    candidates.sort(key=lambda x: x[0], reverse=True)
    result: list[str] = []
    for _, ip in candidates:
        if ip not in result:
            result.append(ip)
    return result or ["127.0.0.1"]


# ==================== 手机端响应式遥控与提词网页 ====================

MOBILE_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<title>PPT 倒计时遥控 &amp; 场控提词</title>
<style>
  *{box-sizing:border-box;-webkit-tap-highlight-color:transparent;}
  body{margin:0;background:#0f172a;color:#f8fafc;font-family:-apple-system,BlinkMacSystemFont,'PingFang SC',sans-serif;padding:14px;max-width:520px;margin:0 auto;}
  .card{background:#1e293b;border:1px solid #334155;border-radius:16px;padding:16px;margin-bottom:14px;}
  .top{text-align:center;}
  .time{font-size:56px;font-weight:800;letter-spacing:2px;font-variant-numeric:tabular-nums;margin:4px 0;}
  .badges{display:flex;justify-content:center;gap:8px;flex-wrap:wrap;margin-top:6px;}
  .badge{font-size:12px;padding:3px 10px;border-radius:999px;background:#334155;color:#cbd5e1;}
  .badge.on{background:#166534;color:#bbf7d0;}
  .badge.warn{background:#854d0e;color:#fef08a;}
  .grid2{display:grid;grid-template-columns:1fr 1fr;gap:10px;}
  .grid3{display:grid;grid-template-columns:1fr 1fr 1fr;gap:8px;}
  button{border:none;border-radius:12px;padding:13px 10px;font-size:15px;font-weight:700;color:#fff;background:#334155;cursor:pointer;}
  button:active{transform:scale(0.96);}
  .primary{background:#2563eb;}
  .danger{background:#dc2626;}
  .amber{background:#d97706;}
  .emerald{background:#059669;}
  .small{padding:9px 8px;font-size:13px;font-weight:600;}
  h3{margin:0 0 10px 0;font-size:14px;color:#94a3b8;font-weight:600;display:flex;justify-content:space-between;align-items:center;}
  .presets{display:flex;flex-wrap:wrap;gap:8px;}
  .presets button{flex:1 1 28%;padding:10px 6px;font-size:14px;}
  textarea{width:100%;min-height:66px;border-radius:12px;border:1px solid #475569;background:#0f172a;color:#fff;padding:10px 12px;font-size:15px;resize:none;outline:none;}
  .quick-phrases{display:flex;flex-wrap:wrap;gap:7px;margin:10px 0;}
  .quick-phrases button{background:#0f172a;border:1px solid #475569;color:#e2e8f0;padding:7px 11px;font-size:13px;font-weight:500;border-radius:999px;}
  .cur-prompter{background:#422006;border:1px solid #f59e0b;color:#fde68a;border-radius:10px;padding:8px 12px;font-size:14px;margin-bottom:10px;display:none;}
  .pin-bar{display:none;gap:8px;align-items:center;margin-bottom:12px;}
  .pin-bar input{flex:1;padding:10px;border-radius:10px;border:1px solid #475569;background:#0f172a;color:#fff;font-size:15px;}
  .toast{position:fixed;bottom:18px;left:50%;transform:translateX(-50%);background:#020617;border:1px solid #38bdf8;color:#e0f2fe;padding:8px 16px;border-radius:999px;font-size:13px;opacity:0;pointer-events:none;transition:opacity .2s;}
</style>
</head>
<body>
  <div id="pinBar" class="card pin-bar">
    <input id="pinInput" type="password" placeholder="请输入访问口令" maxlength="12">
    <button class="primary small" onclick="savePin()">确认口令</button>
  </div>
  <div class="card top">
    <div id="timeText" class="time">--:--</div>
    <div class="badges">
      <span id="bConn" class="badge on">已连接</span>
      <span id="bRun" class="badge">已暂停</span>
      <span id="bMode" class="badge">倒计时</span>
      <span id="bPpt" class="badge">未放映</span>
    </div>
  </div>
  <div class="card">
    <h3>计时遥控</h3>
    <div class="grid2" style="margin-bottom:10px;">
      <button id="btnPlay" class="primary" onclick="act('toggle_play')">▶ 开始</button>
      <button class="amber" onclick="act('reset')">↺ 重置</button>
    </div>
    <div class="grid2" style="margin-bottom:10px;">
      <button onclick="act('sub_min')">-1 分钟</button>
      <button onclick="act('add_min')">+1 分钟</button>
    </div>
    <div class="grid3">
      <button id="btnVis" class="small" onclick="act('toggle_visible')">隐藏卡片</button>
      <button class="small" onclick="act('set_color','#FFFFFF')">纯白字</button>
      <button class="small" onclick="act('set_color','#000000')">纯黑字</button>
    </div>
  </div>
  <div class="card">
    <h3>快捷时长</h3>
    <div id="presets" class="presets"></div>
  </div>
  <div class="card">
    <h3>场控提词 <span style="font-size:12px;color:#fbbf24;">（双屏仅演讲者屏可见）</span></h3>
    <div id="curPrompter" class="cur-prompter"></div>
    <textarea id="prompterInput" placeholder="输入给演讲者的提示语..."></textarea>
    <div class="quick-phrases">
      <button onclick="sendPhrase('还剩 2 分钟')">还剩 2 分钟</button>
      <button onclick="sendPhrase('请加快进度')">请加快进度</button>
      <button onclick="sendPhrase('时间到，请收尾')">时间到，请收尾</button>
      <button onclick="sendPhrase('接下来进入提问环节')">进入提问环节</button>
      <button onclick="sendPhrase('请注意麦克风距离')">注意麦克风</button>
    </div>
    <div class="grid2">
      <button class="emerald" onclick="sendPrompter()">发送提词</button>
      <button class="danger" onclick="act('prompter_clear')">清除提词</button>
    </div>
  </div>
  <div id="toast" class="toast"></div>
<script>
  var pin = localStorage.getItem('ppt_rc_pin') || '';
  document.getElementById('pinInput').value = pin;
  var renderedPresets = '';
  function showToast(msg){
    var t=document.getElementById('toast');t.textContent=msg;t.style.opacity='1';
    clearTimeout(t._tm);t._tm=setTimeout(function(){t.style.opacity='0';},1800);
  }
  function savePin(){ pin=document.getElementById('pinInput').value.trim(); localStorage.setItem('ppt_rc_pin',pin); showToast('口令已保存'); }
  function act(cmd,val){
    var body='cmd='+encodeURIComponent(cmd)+'&val='+encodeURIComponent(val||'')+'&pin='+encodeURIComponent(pin);
    fetch('/api/action',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded','X-Pin':pin},body:body})
    .then(function(r){ if(r.status===401){document.getElementById('pinBar').style.display='flex';showToast('口令错误');return;} poll(); })
    .catch(function(){ showToast('连接电脑失败，请检查热点/Wi-Fi'); });
  }
  function sendPrompter(){ var v=document.getElementById('prompterInput').value.trim(); if(!v){showToast('请先输入提词');return;} act('prompter_send',v); showToast('已发送'); }
  function sendPhrase(txt){ document.getElementById('prompterInput').value=txt; act('prompter_send',txt); showToast('已发送：'+txt); }
  function poll(){
    fetch('/api/state').then(function(r){return r.json();}).then(function(d){
      document.getElementById('timeText').textContent=d.time;
      var bc=document.getElementById('bConn');bc.textContent='已连接';bc.className='badge on';
      var br=document.getElementById('bRun');
      if(d.delay>0){br.textContent='等待 '+d.delay+'s';br.className='badge warn';}
      else if(d.running){br.textContent='计时中';br.className='badge on';}
      else{br.textContent='已暂停';br.className='badge';}
      document.getElementById('bMode').textContent=d.mode==='countup'?'正计时':'倒计时';
      var bp=document.getElementById('bPpt');bp.textContent=d.ppt?'放映中':'未放映';bp.className=d.ppt?'badge on':'badge';
      document.getElementById('btnPlay').textContent=d.running?'⏸ 暂停':'▶ 开始';
      document.getElementById('btnVis').textContent=d.visible?'隐藏卡片':'显示卡片';
      if(d.pinRequired){document.getElementById('pinBar').style.display='flex';}
      var cp=document.getElementById('curPrompter');
      if(d.prompter){cp.style.display='block';cp.textContent='当前显示中：'+d.prompter;}else{cp.style.display='none';}
      var key=(d.presets||[]).join(',');
      if(key&&key!==renderedPresets){
        renderedPresets=key;var box=document.getElementById('presets');box.innerHTML='';
        d.presets.forEach(function(m){
          var b=document.createElement('button');b.textContent=m+' 分钟';
          b.onclick=function(){act('set_duration',String(m*60));showToast('已切换为 '+m+' 分钟');};
          box.appendChild(b);
        });
      }
    }).catch(function(){ var bc=document.getElementById('bConn');bc.textContent='重连中...';bc.className='badge warn'; });
  }
  poll(); setInterval(poll, 500);
</script>
</body>
</html>"""


class RemoteServer:
    """内置多线程轻量 HTTP 服务器，供局域网手机浏览器遥控与发提词。"""

    def __init__(
        self,
        get_state: Callable[[], dict[str, Any]],
        on_action: Callable[[str, str], None],
    ) -> None:
        self._get_state = get_state
        self._on_action = on_action
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port: int = 18666
        self.pin: str = ""
        self.last_error: str = ""

    @property
    def is_running(self) -> bool:
        return self._server is not None

    def start(self, port: int, pin: str) -> bool:
        self.stop()
        self.port = port
        self.pin = (pin or "").strip()
        self.last_error = ""

        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def _send(self, code: int, content_type: str, body: str) -> None:
                data = body.encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:  # noqa: N802
                path = self.path.split("?", 1)[0]
                if path in ("/", "/index.html"):
                    self._send(200, "text/html; charset=utf-8", MOBILE_HTML)
                elif path == "/api/state":
                    state = outer._get_state()
                    state["pinRequired"] = bool(outer.pin)
                    self._send(200, "application/json; charset=utf-8", json.dumps(state, ensure_ascii=False))
                else:
                    self._send(404, "text/plain; charset=utf-8", "Not Found")

            def do_POST(self) -> None:  # noqa: N802
                path = self.path.split("?", 1)[0]
                if path != "/api/action":
                    self._send(404, "text/plain; charset=utf-8", "Not Found")
                    return
                length = int(self.headers.get("Content-Length", "0") or "0")
                body = self.rfile.read(min(length, 65536)).decode("utf-8", errors="ignore")
                form = {k: v[0] for k, v in urllib.parse.parse_qs(body).items()}
                provided = self.headers.get("X-Pin", "") or form.get("pin", "")
                if outer.pin and provided != outer.pin:
                    self._send(401, "application/json; charset=utf-8", '{"ok":false,"error":"pin_invalid"}')
                    return
                cmd = form.get("cmd", "")
                val = form.get("val", "")
                if cmd:
                    outer._on_action(cmd, val)
                self._send(200, "application/json; charset=utf-8", '{"ok":true}')

        try:
            ThreadingHTTPServer.allow_reuse_address = True
            self._server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
            self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
            self._thread.start()
            return True
        except Exception as exc:
            self.last_error = str(exc)
            self._server = None
            return False

    def update_pin(self, pin: str) -> None:
        self.pin = (pin or "").strip()

    def stop(self) -> None:
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None
