import ctypes
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import winreg
from ctypes import wintypes
from pathlib import Path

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

STEAM_GAME_NAME = "HLL-Win64-Shipping.exe"
EPIC_GAME_NAME = "HLLEpicGamesStore-Win64-Shipping.exe"
EPIC_APP_ID = "3e02273b543f4ff0a1c24d3b534a9ac3"
EPIC_ITEM_ID = "581c8d4fd9574884bff66cbdbaa42def"
EPIC_LAUNCH_URI = "com.epicgames.launcher://apps/%s?action=launch&silent=true" % EPIC_APP_ID
EPIC_INSTALLATIONS = os.path.join(
    os.environ.get("LOCALAPPDATA", ""), "com.epicgames.eglv2", "installations.jsonl"
)

LAUNCH_HLL_NAME = "Launch_HLL.exe"
OFFICIAL_BACKUP_NAME = "Launch_HLL.exe.official"
PROXY_SIZE_THRESHOLD = 10 * 1024 * 1024
EPIC_START_TIMEOUT = 300.0
EPIC_RESTORE_TIMEOUT = 30.0
APP_VERSION = "b0.2"


def is_frozen():
    return bool(getattr(sys, "frozen", False))


def app_root():
    if is_frozen():
        base = Path(sys.executable).resolve().parent
        for candidate in [base, *base.parents]:
            if (candidate / "HLL" / "Binaries" / "Win64").is_dir():
                return str(candidate)
        return str(base)
    return os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))


def resource_path(name):
    if is_frozen():
        base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, name)


JS_STEAM = resource_path("HLLoffline_start.js")
JS_EPIC = resource_path("HLLoffline_start_epic.js")
LOG_PATH = os.path.join(tempfile.gettempdir(), "HLLoffline_start_last_run.log")

RUNTIME_FILES = (
    (os.path.join("HLL", "Binaries", "Win64", "dwmapi.dll"), "UE4SS 注入代理"),
    (os.path.join("HLL", "Binaries", "Win64", "ue4ss", "UE4SS.dll"), "UE4SS 本体"),
    (
        os.path.join("HLL", "Binaries", "Win64", "ue4ss", "Mods", "HLL_Offline", "Scripts", "main.lua"),
        "HLL_Offline 模组",
    ),
)
STORE_LABELS = {"steam": "Steam", "epic": "Epic Games Store"}


def use_root(root):
    global ROOT, WIN64, STEAM_GAME, EPIC_GAME, EPIC_LAUNCH_HLL, EPIC_BACKUP
    ROOT = os.path.abspath(root)
    WIN64 = os.path.join(ROOT, "HLL", "Binaries", "Win64")
    STEAM_GAME = os.path.join(WIN64, STEAM_GAME_NAME)
    EPIC_GAME = os.path.join(WIN64, EPIC_GAME_NAME)
    EPIC_LAUNCH_HLL = os.path.join(ROOT, LAUNCH_HLL_NAME)
    EPIC_BACKUP = os.path.join(ROOT, OFFICIAL_BACKUP_NAME)


SELF_ROOT = app_root()
use_root(SELF_ROOT)

log_file = None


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
            ["tasklist", "/FI", "IMAGENAME eq " + image, "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            errors="ignore",
        )
        return image.lower() in result.stdout.lower()
    except Exception:
        return False


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def registry_value(root, path, name):
    try:
        with winreg.OpenKey(root, path) as key:
            value, _ = winreg.QueryValueEx(key, name)
            return value
    except OSError:
        return None


def _normalize_root(root):
    try:
        return os.path.normpath(os.path.abspath(root))
    except Exception:
        return None


def _is_game_root(root, game_name):
    return os.path.isfile(os.path.join(root, "HLL", "Binaries", "Win64", game_name))


def _add_root(roots, seen, root, game_name):
    root = _normalize_root(root)
    if not root or not _is_game_root(root, game_name):
        return
    key = os.path.normcase(root)
    if key in seen:
        return
    seen.add(key)
    roots.append(root)


def _iter_json_records(path):
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            text = f.read()
    except OSError:
        return
    try:
        yield json.loads(text)
        return
    except Exception:
        pass
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            yield json.loads(line)
        except Exception:
            continue


def _collect_epic_dirs(value, output):
    if isinstance(value, dict):
        directory = value.get("dir")
        if isinstance(directory, str):
            output.append(directory)
        for child in value.values():
            _collect_epic_dirs(child, output)
    elif isinstance(value, list):
        for child in value:
            _collect_epic_dirs(child, output)


def find_steam_roots():
    roots = []
    seen = set()
    _add_root(roots, seen, SELF_ROOT, STEAM_GAME_NAME)

    steam_path = registry_value(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath")
    if not steam_path:
        steam_exe = registry_value(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamExe")
        if steam_exe:
            steam_path = os.path.dirname(str(steam_exe))
    if not steam_path:
        return roots

    steam_path = _normalize_root(str(steam_path).replace("/", os.sep))
    libraries = []
    if steam_path:
        libraries.append(steam_path)
        vdf = os.path.join(steam_path, "steamapps", "libraryfolders.vdf")
        try:
            with open(vdf, "r", encoding="utf-8", errors="ignore") as f:
                text = f.read()
        except OSError:
            text = ""
        for match in re.finditer(r'"path"\s+"((?:[^"\\]|\\.)*)"', text):
            raw = match.group(1)
            try:
                library = json.loads('"' + raw + '"')
            except Exception:
                library = raw.replace("\\\\", "\\")
            library = _normalize_root(library)
            if library:
                libraries.append(library)

    for library in libraries:
        _add_root(roots, seen, os.path.join(library, "steamapps", "common", "Hell Let Loose"), STEAM_GAME_NAME)
    return roots


def find_epic_roots():
    roots = []
    seen = set()
    _add_root(roots, seen, SELF_ROOT, EPIC_GAME_NAME)

    data_dir = os.path.dirname(EPIC_INSTALLATIONS)
    metadata_paths = [
        EPIC_INSTALLATIONS,
        EPIC_INSTALLATIONS + ".prev",
        os.path.join(data_dir, "last-played.json"),
    ]
    for metadata_path in metadata_paths:
        if not os.path.isfile(metadata_path):
            continue
        for record in _iter_json_records(metadata_path):
            directories = []
            _collect_epic_dirs(record, directories)
            for directory in directories:
                _add_root(roots, seen, directory, EPIC_GAME_NAME)
    return roots


def runtime_problem(root):
    for relative, label in RUNTIME_FILES:
        if not os.path.isfile(os.path.join(root, relative)):
            return label
    return None


def select_installation(args):
    force_steam = any(value.lower() == "--steam" for value in args)
    force_epic = any(value.lower() == "--epic" for value in args)
    if force_steam and force_epic:
        fail("--steam 和 --epic 不能同时指定。")

    candidates = []
    for root in find_steam_roots():
        candidates.append({"store": "steam", "label": STORE_LABELS["steam"], "root": root})
    for root in find_epic_roots():
        candidates.append({"store": "epic", "label": STORE_LABELS["epic"], "root": root})
    if force_steam:
        candidates = [item for item in candidates if item["store"] == "steam"]
    if force_epic:
        candidates = [item for item in candidates if item["store"] == "epic"]

    if not candidates:
        fail("找不到 Steam 或 Epic 版的游戏主程序。请确认游戏已安装；运行时文件仍需放在各自游戏根目录。")
    if len(candidates) == 1:
        return candidates[0]

    print("[bypass] 检测到多个游戏安装：", flush=True)
    for index, item in enumerate(candidates, 1):
        print("  %d) %s: %s" % (index, item["label"], item["root"]), flush=True)
    while True:
        try:
            selection = input("请选择要启动的版本 [1-%d]，输入 q 退出: " % len(candidates)).strip().lower()
        except (EOFError, OSError, KeyboardInterrupt):
            print("\n[bypass] 已取消选择。", flush=True)
            return None
        if selection in ("q", "quit", "exit"):
            print("[bypass] 已退出。", flush=True)
            return None
        try:
            choice = int(selection)
        except ValueError:
            print("[bypass] 请输入列表中的编号。", flush=True)
            continue
        if 1 <= choice <= len(candidates):
            return candidates[choice - 1]
        print("[bypass] 请输入 1 到 %d 之间的编号。" % len(candidates), flush=True)


def epic_root_for_proxy():
    if _is_game_root(SELF_ROOT, EPIC_GAME_NAME):
        return SELF_ROOT
    roots = find_epic_roots()
    if len(roots) == 1:
        return roots[0]
    with_backup = [root for root in roots if os.path.isfile(os.path.join(root, OFFICIAL_BACKUP_NAME))]
    if len(with_backup) == 1:
        return with_backup[0]
    return roots[0] if roots else None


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


def local_epic_product_user_id(epic_user_id):
    digest = hashlib.sha256(("HLL_EPIC:" + str(epic_user_id)).encode("utf-8")).hexdigest()
    return "0002" + digest[:28]


def arg_value(args, prefix):
    prefix_lower = prefix.lower()
    for value in args:
        if value.lower().startswith(prefix_lower):
            return value.split("=", 1)[1]
    return ""


def open_log():
    global log_file
    try:
        log_file = open(LOG_PATH, "w", encoding="utf-8")
    except OSError:
        log_file = None


def close_log():
    global log_file
    try:
        if log_file is not None:
            log_file.close()
    except Exception:
        pass
    log_file = None


def log_write(message):
    if log_file is not None:
        try:
            log_file.write(json.dumps(message, ensure_ascii=False) + "\n")
            log_file.flush()
        except Exception:
            pass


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


def wait_for_process_appear(image, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if tasklist_has(image):
            return True
        time.sleep(1)
    return False


def wait_for_process_exit(image):
    while tasklist_has(image):
        time.sleep(2)


def wait_for_frida_process(pid, image):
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
        while tasklist_has(image):
            time.sleep(2)


def launch_with_frida(game_path, game_args, env, js_text, wait_image, cwd):
    device = frida.get_local_device()
    pid = None
    session = None
    try:
        pid = device.spawn([game_path] + game_args, env=env, cwd=cwd, stdio="inherit")
        session = device.attach(pid)
        script = session.create_script(js_text)
        script.on("message", on_message)
        script.load()
        device.resume(pid)
        print("[bypass] 游戏已启动，保持此窗口运行直到游戏退出。", flush=True)
        wait_for_frida_process(pid, wait_image)
    finally:
        try:
            if session:
                session.detach()
        except Exception:
            pass


def run_steam():
    if not os.path.isfile(STEAM_GAME):
        fail("找不到 Steam 版游戏可执行文件。")
    if not os.path.isfile(JS_STEAM):
        fail("找不到 Steam EOS shim 脚本。")
    problem = runtime_problem(ROOT)
    if problem:
        fail("找不到" + problem + "。请先把完整的 HLL_Offline 运行时文件解压到该游戏根目录。")
    if not tasklist_has("steam.exe"):
        fail("Steam 没有运行，请先启动并登录 Steam。")
    if tasklist_has(STEAM_GAME_NAME):
        fail("游戏已经在运行，请先正常退出游戏。")

    steam_id64, persona = active_steam_account()
    product_user_id = local_product_user_id(steam_id64)
    if not re.fullmatch(r"[0-9a-f]{32}", product_user_id):
        fail("无法生成有效的本地登录身份。")

    try:
        with open(JS_STEAM, "r", encoding="utf-8") as f:
            js = f.read()
    except OSError as exc:
        fail("读取 Steam EOS shim 脚本失败: " + str(exc))
    placeholder = "__HLL_LOCAL_PRODUCT_USER_ID__"
    if placeholder not in js:
        fail("Steam EOS shim 脚本缺少账号身份占位符。")
    js = js.replace(placeholder, product_user_id)

    open_log()
    label = persona if persona else "SteamID64"
    print("[bypass] 当前 Steam 账号: %s (%s)" % (label, steam_id64), flush=True)
    print("[bypass] 正在启动游戏...", flush=True)

    env = os.environ.copy()
    env.update(STEAM_ENV)
    try:
        launch_with_frida(STEAM_GAME, [], env, js, STEAM_GAME_NAME, os.path.dirname(STEAM_GAME))
        print("[bypass] 游戏已退出。", flush=True)
        return 0
    except Exception as exc:
        print("[bypass] 启动失败: " + str(exc), flush=True)
        pause_on_error()
        return 1
    finally:
        close_log()


def run_epic_proxy(args):
    if not os.path.isfile(EPIC_GAME):
        print("[bypass] 找不到 Epic 版游戏可执行文件。", flush=True)
        return 1
    if not os.path.isfile(JS_EPIC):
        print("[bypass] 找不到 Epic EOS shim 脚本。", flush=True)
        return 1
    if tasklist_has(EPIC_GAME_NAME):
        print("[bypass] 游戏已经在运行，请先退出游戏。", flush=True)
        return 1

    epic_id = arg_value(args, "-epicuserid=")
    epic_name = arg_value(args, "-epicusername=")
    if not epic_id:
        print("[bypass] 没有收到 Epic 登录账号信息。", flush=True)
        return 1

    try:
        with open(JS_EPIC, "r", encoding="utf-8") as f:
            js = f.read()
    except OSError as exc:
        print("[bypass] 读取 Epic EOS shim 脚本失败: " + str(exc), flush=True)
        return 1

    # The current Epic flow uses real EOS Auth/Connect.  The placeholder is
    # kept only for the unused local-identity fallback path in the shim.
    placeholder = "__HLL_LOCAL_PRODUCT_USER_ID__"
    if placeholder in js:
        js = js.replace(placeholder, local_epic_product_user_id(epic_id))

    open_log()
    print("[bypass] 当前 Epic 账号: %s (%s)" % (epic_name or "Epic", epic_id), flush=True)
    print("[bypass] 正在启动游戏...", flush=True)

    env = os.environ.copy()
    game_args = list(args) + ["-log"]
    try:
        launch_with_frida(EPIC_GAME, game_args, env, js, EPIC_GAME_NAME, ROOT)
        print("[bypass] 游戏已退出。", flush=True)
        return 0
    except Exception as exc:
        print("[bypass] 启动失败: " + str(exc), flush=True)
        return 1
    finally:
        close_log()


def restore_official(backup_path, launch_path):
    if not os.path.isfile(backup_path):
        return False
    deadline = time.monotonic() + EPIC_RESTORE_TIMEOUT
    while True:
        try:
            shutil.copy2(backup_path, launch_path)
            os.remove(backup_path)
            return True
        except OSError:
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.5)


def run_epic_frontend():
    if not is_frozen():
        fail("Epic 模式只支持打包后的 HLLoffline_start.exe。")
    if not os.path.isfile(EPIC_GAME):
        fail("找不到 Epic 版游戏可执行文件。")
    if not os.path.isfile(JS_EPIC):
        fail("找不到 Epic EOS shim 脚本。")
    if tasklist_has(EPIC_GAME_NAME):
        fail("游戏已经在运行，请先退出游戏。")

    problem = runtime_problem(ROOT)
    if problem:
        fail("找不到" + problem + "。请先把完整的 HLL_Offline 运行时文件解压到该游戏根目录。")

    self_path = Path(sys.executable).resolve()
    launch_path = Path(EPIC_LAUNCH_HLL).resolve()
    backup_path = Path(EPIC_BACKUP).resolve()
    if self_path == launch_path:
        fail("请运行 HLLoffline_start.exe，不要直接双击 Launch_HLL.exe。")
    if not launch_path.is_file():
        fail("找不到官方 Launch_HLL.exe。")
    if tasklist_has(LAUNCH_HLL_NAME):
        fail("Launch_HLL.exe 正在运行，请先退出相关进程。")

    backup_ready = False
    exit_code = 1
    try:
        self_hash = sha256_file(self_path)
        launch_hash = sha256_file(launch_path)
        launch_size = launch_path.stat().st_size
        if launch_hash == self_hash:
            if not os.path.isfile(backup_path):
                raise RuntimeError("Launch_HLL.exe 已被代理替换，但找不到官方备份。请先通过 Epic 修复游戏文件。")
            backup_ready = True
        else:
            if launch_size > PROXY_SIZE_THRESHOLD:
                if not os.path.isfile(backup_path):
                    raise RuntimeError("检测到旧的 Launch_HLL.exe 代理，但缺少官方备份。请先通过 Epic 修复游戏文件。")
                backup_ready = True
            else:
                shutil.copy2(launch_path, backup_path)
                backup_ready = True
            shutil.copy2(self_path, launch_path)

        print("[bypass] 已临时替换 Launch_HLL.exe，游戏退出后会自动恢复。", flush=True)
        if not tasklist_has("EpicGamesLauncher.exe"):
            print("[bypass] Epic Games Launcher 未运行，将尝试通过链接启动。", flush=True)

        try:
            os.startfile(EPIC_LAUNCH_URI)
        except OSError as exc:
            raise RuntimeError("无法调用 Epic 启动器: " + str(exc))

        print("[bypass] 正在通过 Epic 启动器启动游戏，请等待游戏窗口出现...", flush=True)
        if not wait_for_process_appear(EPIC_GAME_NAME, EPIC_START_TIMEOUT):
            raise RuntimeError("没有检测到游戏进程。请确认 Epic 已登录、游戏安装完整，然后重试。")

        print("[bypass] 游戏已启动。请保持此窗口运行，不要关闭；游戏退出后会自动恢复官方启动器。", flush=True)
        wait_for_process_exit(EPIC_GAME_NAME)
        print("[bypass] 游戏已退出。", flush=True)
        exit_code = 0
    except KeyboardInterrupt:
        print("[bypass] 已中断。", flush=True)
    except Exception as exc:
        print("[bypass] " + str(exc), flush=True)
    finally:
        if backup_ready:
            if tasklist_has(EPIC_GAME_NAME):
                print("[bypass] 游戏仍在运行，暂不恢复官方 Launch_HLL.exe；退出游戏后请重新运行本启动器。", flush=True)
                exit_code = 1
            else:
                if restore_official(str(backup_path), str(launch_path)):
                    print("[bypass] 已恢复官方 Launch_HLL.exe。", flush=True)
                else:
                    print("[bypass] 恢复官方 Launch_HLL.exe 失败；备份保留在 " + str(backup_path), flush=True)
                    exit_code = 1
    return exit_code


def restore_mode():
    if tasklist_has(EPIC_GAME_NAME):
        fail("游戏正在运行，请先退出游戏再恢复官方 Launch_HLL.exe。")
    restored = 0
    for root in find_epic_roots():
        backup = os.path.join(root, OFFICIAL_BACKUP_NAME)
        launch = os.path.join(root, LAUNCH_HLL_NAME)
        if not os.path.isfile(backup):
            continue
        if restore_official(backup, launch):
            print("[bypass] 已恢复官方 Launch_HLL.exe: " + root, flush=True)
            restored += 1
        else:
            fail("恢复官方 Launch_HLL.exe 失败。备份保留在 " + backup)
    if restored == 0:
        print("[bypass] 没有找到需要恢复的官方 Launch_HLL.exe 备份。", flush=True)
    return 0


def main():
    args = sys.argv[1:]
    print("[bypass] HLLoffline_start " + APP_VERSION, flush=True)
    if "--restore" in args:
        return restore_mode()

    proxy_mode = any(value.lower().startswith("-epicuserid=") for value in args)
    if proxy_mode:
        root = epic_root_for_proxy()
        if not root:
            fail("找不到 Epic 版游戏主程序。")
        use_root(root)
        return run_epic_proxy(args)

    selected = select_installation(args)
    if selected is None:
        return 1
    use_root(selected["root"])
    print("[bypass] 使用 %s: %s" % (selected["label"], selected["root"]), flush=True)
    if selected["store"] == "steam":
        rc = run_steam()
    else:
        rc = run_epic_frontend()

    if rc:
        pause_on_error()
    return rc


if __name__ == "__main__":
    sys.exit(main())
