import subprocess, time, os, socket

SSH_USER = "amr"
SSH_PASS = "AmrTunnel2026"
WS_PORT = 8888
DROPBEAR_PORT = 8022
CF_TOKEN = "eyJhIjoiYTNiOTM4OTIyOGU4NDg1NWI4MTY5N2IzYjJjYTc1ZjQiLCJ0IjoiNmYyY2VkODctMWUwZC00YmRiLTgzNGQtYjlmODBlZDIwYjI3IiwicyI6Ik1tWmhOV00zWm1JdE5XVm1aUzAwWWpobUxXRmhORFl0WlRZM1kyWTJNelZsWXpJdyJ9"

# 1. تثبيت Dropbear وإنشاء المستخدم
subprocess.run("apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq dropbear curl", shell=True, check=True)
os.makedirs("/etc/dropbear", exist_ok=True)
if not os.path.exists("/etc/dropbear/dropbear_ed25519_host_key"):
    subprocess.run("dropbearkey -t ed25519 -f /etc/dropbear/dropbear_ed25519_host_key", shell=True, check=True)
subprocess.run(f"id {SSH_USER} >/dev/null 2>&1 || useradd -m -s /bin/bash {SSH_USER}", shell=True, check=True)
subprocess.run(f"echo '{SSH_USER}:{SSH_PASS}' | chpasswd", shell=True, check=True)

# 2. كتابة بروكسي WebSocket v2
os.makedirs("/opt/ssh-ws", exist_ok=True)
ws_proxy_script = f'''import asyncio, base64, hashlib
LISTEN_HOST = "0.0.0.0"
LISTEN_PORT = {WS_PORT}
SSH_HOST, SSH_PORT = "127.0.0.1", {DROPBEAR_PORT}
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
LOG_PATH = "/tmp/ws.log"
TRACE_BODY = "fl=0f0\\nh=www.speedtest.net\\nip=127.0.0.1\\nts=0\\nvisit_scheme=https\\nuag=HTTP Custom\\ncolo=CAI\\nsliver=none\\nhttp=http/1.1\\nloc=EG\\ntls=off\\nsni=off\\nwarp=off\\ngateway=off\\nrbi=off\\nkex=X25519\\n"

def log(msg):
    try:
        with open(LOG_PATH, "a") as f: f.write(msg + "\\n")
    except Exception: pass

async def pipe(r, w):
    try:
        while True:
            d = await r.read(32768)
            if not d: break
            w.write(d)
            await w.drain()
    except Exception: pass
    finally:
        try: w.close()
        except Exception: pass

class BufferedConn:
    def __init__(self, r):
        self.r = r
        self.buf = bytearray()
    async def read_block(self):
        while True:
            for sep in (b"\\r\\n\\r\\n", b"\\n\\n"):
                i = self.buf.find(sep)
                if i != -1:
                    b = bytes(self.buf[:i])
                    del self.buf[:i + len(sep)]
                    return b
            c = await self.r.read(4096)
            if not c or len(self.buf) + len(c) > 65536:
                self.buf += c
                b = bytes(self.buf)
                self.buf.clear()
                return b
            self.buf += c
    def take_buffered(self):
        b = bytes(self.buf)
        self.buf.clear()
        return b
    async def read(self, n):
        if self.buf:
            b = bytes(self.buf[:n])
            del self.buf[:len(b)]
            return b
        return await self.r.read(n)

async def handle(cr, cw):
    peer = cw.get_extra_info("peername")
    conn = BufferedConn(cr)
    try:
        upgraded = False
        for _ in range(6):
            raw = await conn.read_block()
            if not raw: return
            if b"websocket" in raw.lower():
                key = ""
                for line in raw.decode("iso-8859-1", errors="replace").replace("\\r\\n", "\\n").split("\\n")[1:]:
                    if ":" in line:
                        k, v = line.split(":", 1)
                        if k.strip().lower() == "sec-websocket-key": key = v.strip()
                src = (key if key else "dGhlIHNhbXBsZSBub25jZQ==") + WS_GUID
                accept = base64.b64encode(hashlib.sha1(src.encode()).digest()).decode()
                cw.write(f"HTTP/1.1 101 Switching Protocols\\r\\nUpgrade: websocket\\r\\nConnection: Upgrade\\r\\nSec-WebSocket-Accept: {{accept}}\\r\\n\\r\\n".encode())
                await cw.drain()
                upgraded = True
                log(f"[{{peer}}] 101 sent")
                break
            else:
                body = TRACE_BODY.encode()
                cw.write(f"HTTP/1.1 200 OK\\r\\nContent-Type: text/plain\\r\\nContent-Length: {{len(body)}}\\r\\nConnection: keep-alive\\r\\n\\r\\n".encode() + body)
                await cw.drain()
        if not upgraded: return
        sr, sw = await asyncio.open_connection(SSH_HOST, SSH_PORT)
        buf = conn.take_buffered()
        if buf:
            sw.write(buf)
            await sw.drain()
        await asyncio.gather(pipe(conn, sw), pipe(sr, cw))
    except Exception as e: log(f"err: {{e}}")
    finally:
        try: cw.close()
        except Exception: pass

async def main():
    srv = await asyncio.start_server(handle, LISTEN_HOST, LISTEN_PORT)
    log(f"WS proxy OK on {{LISTEN_PORT}}")
    async with srv: await srv.serve_forever()

if __name__ == "__main__": asyncio.run(main())
'''
with open("/opt/ssh-ws/ws_proxy.py", "w") as f: f.write(ws_proxy_script)

# 3. تشغيل Dropbear والبروكسي
subprocess.run("pkill -x dropbear || true; pkill -f ws_proxy.py || true; pkill -f cloudflared || true", shell=True)
time.sleep(1)
subprocess.Popen(f"dropbear -F -E -p {DROPBEAR_PORT} >>/var/log/ssh-users.log 2>&1", shell=True, start_new_session=True)
subprocess.Popen("python3 /opt/ssh-ws/ws_proxy.py > /tmp/ws_err.log 2>&1", shell=True, start_new_session=True)
time.sleep(2)

# 4. اختبار محلي للبايلود
s1 = b"GET /cdn-cgi/trace HTTP/1.1\r\nHost: www.speedtest.net\r\nConnection: Keep-Alive\r\n\r\n"
s2 = b"GET-RAY / HTTP/1.1\r\nHost: localhost \r\nUpgrade: websocket https://t.me/HY_N_E_T by \n@Mohammed_AL_SWERKI \r\n\r\n"
s = socket.create_connection(("127.0.0.1", WS_PORT), timeout=10)
s.settimeout(10)
s.sendall(s1 + s2)
data = b""
try:
    while b"SSH-" not in data and len(data) < 16384:
        d = s.recv(4096)
        if not d: break
        data += d
except socket.timeout: pass
s.close()
local_ok = data.count(b"200 OK") >= 1 and b"101" in data and b"SSH-" in data
print("LOCAL TEST:", "PASS (200 -> 101 -> SSH)" if local_ok else f"FAIL -> {open('/tmp/ws_err.log').read()}")

# 5. فتح نفق Cloudflare بالتوكن الثابت
if not os.path.exists("/usr/local/bin/cloudflared"):
    subprocess.run("wget -q -O /usr/local/bin/cloudflared https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 && chmod +x /usr/local/bin/cloudflared", shell=True, check=True)
subprocess.run("rm -f /tmp/cf_token.log", shell=True)
with open("/tmp/cf_token.log", "w") as log_file:
    subprocess.Popen(["/usr/local/bin/cloudflared", "tunnel", "--no-autoupdate", "run", "--token", CF_TOKEN], stdout=log_file, stderr=subprocess.STDOUT, start_new_session=True)

tunnel_ok = False
for _ in range(25):
    time.sleep(1)
    if os.path.exists("/tmp/cf_token.log"):
        if "Registered tunnel connection" in open("/tmp/cf_token.log").read():
            tunnel_ok = True
            break

print("="*50)
if tunnel_ok:
    print("HOST: ssh.amrssh.dpdns.org")
    print("PORT: 80")
    print(f"USER: {SSH_USER}")
    print(f"PASS: {SSH_PASS}")
else:
    print("CF ERROR:", open("/tmp/cf_token.log").read())
print("="*50)

# إبقاء الجلسة تعمل في الخلفية لـ Kaggle
while True:
    time.sleep(60)
