import ctypes
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import winreg
from ctypes import wintypes

try:
    import frida
except ImportError:
    print("[bypass] Frida 运行库缺失。", flush=True)
    sys.exit(1)

STEAM_ID64_BASE = 76561197960265728
STEAM_ENV = {
    "SteamAppId": "686810",
    "SteamGameId": "686810",
    "SteamClientLaunch": "1",
}


def is_frozen():
    return bool(getattr(sys, "frozen", False))


def app_root():
    if is_frozen():
        return os.path.dirname(sys.executable)
    return os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))


def resource_path(name):
    if is_frozen():
        base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, name)


ROOT = app_root()
GAME = os.path.join(ROOT, "HLL", "Binaries", "Win64", "HLL-Win64-Shipping.exe")
JS = resource_path("HLLoffline_start.js")
LOG_PATH = os.path.join(tempfile.gettempdir(), "HLLoffline_start_last_run.log")


def pause_on_error():
    try:
        if sys.stdin and sys.stdin.isatty():
            input("按 Enter 关闭...")
    except Exception:
        pass


def fail(message):
    print("[bypass] " + message, flush=True)
    pause_on_error()
    sys.exit(1)


def tasklist_has(image):
    try:
        result = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq " + image, "/NH"],
            capture_output=True,
            text=True,
            errors="ignore",
        )
        return image.lower() in result.stdout.lower()
    except Exception:
        return False


def registry_value(root, path, name):
    try:
        with winreg.OpenKey(root, path) as key:
            value, _ = winreg.QueryValueEx(key, name)
            return value
    except OSError:
        return None


def steam_persona(steam_id64):
    steam_path = registry_value(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath")
    if not steam_path:
        return None
    vdf = os.path.join(str(steam_path).replace("/", os.sep), "config", "loginusers.vdf")
    try:
        with open(vdf, "r", encoding="utf-8", errors="ignore") as f:
            text = f.read()
    except OSError:
        return None
    for match in re.finditer(r'"(\d{17})"\s*\{(.*?)\}', text, re.S):
        if match.group(1) == str(steam_id64):
            persona = re.search(r'"PersonaName"\s+"([^"]*)"', match.group(2))
            if persona:
                return persona.group(1)
    return None


def active_steam_account():
    if not tasklist_has("steam.exe"):
        fail("Steam 没有运行，请先启动并登录 Steam。")
    active_user = registry_value(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam\ActiveProcess", "ActiveUser")
    if active_user is None or int(active_user) <= 0:
        fail("没有检测到当前已登录的 Steam 账号。")
    steam_id64 = STEAM_ID64_BASE + int(active_user)
    return steam_id64, steam_persona(steam_id64)


def local_product_user_id(steam_id64):
    digest = hashlib.sha256(("HLL_LOCAL:" + str(steam_id64)).encode("ascii")).hexdigest()
    return "0002" + digest[:28]


def on_message(message, data):
    try:
        if message.get("type") == "error":
            print("[bypass] Frida 错误: " + str(message), flush=True)
            log_write(message)
            return
        payload = message.get("payload") or {}
        tag = payload.get("tag")
        value = payload.get("data")
        if tag in (
            "http.connect",
            "http.request",
            "http.send.blocked",
            "http.response",
            "http.read",
            "http.writedata",
        ):
            return
        log_write(message)
        if tag == "probe" and value == "script loaded":
            print("[bypass] Frida 注入完成。", flush=True)
        elif tag == "probe.err":
            print("[bypass] " + str(value), flush=True)
        elif tag == "eos.user_identity":
            print("[bypass] " + str(value), flush=True)
    except Exception as exc:
        print("[bypass] 处理 Frida 消息出错: " + str(exc), flush=True)


log_file = None


def log_write(message):
    if log_file is not None:
        try:
            log_file.write(json.dumps(message, ensure_ascii=False) + "\n")
            log_file.flush()
        except Exception:
            pass


if not os.path.isfile(GAME):
    fail("找不到游戏可执行文件。")
if not os.path.isfile(JS):
    fail("找不到 EOS shim 脚本。")
if tasklist_has("HLL-Win64-Shipping.exe"):
    fail("游戏已经在运行，请先正常退出游戏。")

steam_id64, persona = active_steam_account()
product_user_id = local_product_user_id(steam_id64)
if not re.fullmatch(r"[0-9a-f]{32}", product_user_id):
    fail("无法生成有效的本地登录身份。")

try:
    with open(JS, "r", encoding="utf-8") as f:
        js = f.read()
except OSError as exc:
    fail("读取 EOS shim 脚本失败: " + str(exc))
placeholder = "__HLL_LOCAL_PRODUCT_USER_ID__"
if placeholder not in js:
    fail("EOS shim 脚本缺少账号身份占位符。")
js = js.replace(placeholder, product_user_id)

try:
    log_file = open(LOG_PATH, "w", encoding="utf-8")
except OSError:
    log_file = None

label = persona if persona else "SteamID64"
print("[bypass] 当前 Steam 账号: %s (%s)" % (label, steam_id64), flush=True)
print("[bypass] 正在启动游戏...", flush=True)

env = os.environ.copy()
env.update(STEAM_ENV)
device = frida.get_local_device()
pid = None
session = None
try:
    pid = device.spawn(
        [GAME],
        env=env,
        cwd=os.path.dirname(GAME),
        stdio="inherit",
    )
    session = device.attach(pid)
    script = session.create_script(js)
    script.on("message", on_message)
    script.load()
    device.resume(pid)
    print("[bypass] 游戏已启动，保持此窗口运行直到游戏退出。", flush=True)

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    handle = kernel32.OpenProcess(0x00100000, False, pid)
    if handle:
        try:
            while True:
                result = kernel32.WaitForSingleObject(handle, 500)
                if result == 0:
                    break
                if result != 0x102:
                    break
        finally:
            kernel32.CloseHandle(handle)
    else:
        while tasklist_has("HLL-Win64-Shipping.exe"):
            time.sleep(2)

    print("[bypass] 游戏已退出。", flush=True)
except KeyboardInterrupt:
    print("[bypass] 已中止。", flush=True)
except Exception as exc:
    print("[bypass] 启动失败: " + str(exc), flush=True)
    try:
        if pid:
            device.kill(pid)
    except Exception:
        pass
    pause_on_error()
    sys.exit(1)
finally:
    try:
        if session:
            session.detach()
    except Exception:
        pass
    if log_file is not None:
        log_file.close()

os._exit(0)
