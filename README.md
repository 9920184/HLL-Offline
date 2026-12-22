# HLL_Offline
HLL Offline是给《Hell Let Loose》做的一套离线启动包：绕过启动器、UE4SS 和bot模组都在里面
当前版本：v0.1。

## 能做什么

- 直接启动游戏，不走 `Launch_HLL.exe` 的 EAC 启动流程
- 按当前 Steam 登录账号生成对应的本地 EOS 身份
- 用 UE4SS 加载 `HLL_Offline` 模组
- 模组有离线服务器列表和机器人，自己开图玩、测试都够用
- 启动器做成了单个 exe，不用另装 Python / Frida

## 使用前

- Windows 10 / 11
- Steam 版《Hell Let Loose》
- Steam 已登录，并且是你要用的账号

## 使用

1. 从 Releases 下载 `HLL_Offline.zip`。
2. 解压到《Hell Let Loose》根目录，提示覆盖就确认。
3. 运行 `HLLoffline_start.exe`。
4. 启动器的黑窗口别关，游戏退出后它会自己结束。

别用官方 `Launch_HLL.exe` 启动，那个会走 EAC。Steam 没开或者没登录的话，启动器会报错退出。

## Steam 账号

启动器启动时会读取当前 Steam 的登录状态，用当前账号生成一个本地身份。换账号后重新运行就行，不需要改配置。

包里没有保存账号密码，也没有写死任何人的 SteamID / token。游戏本体由 Steam 客户端登录；EOS 登录由本地 shim 接管，不会连接线上 EOS 服务。

## 包里有什么

| 路径 | 用途 |
| --- | --- |
| `HLLoffline_start.exe` | 绕过启动器 |
| `HLL\Binaries\Win64\dwmapi.dll` | UE4SS 注入代理 |
| `HLL\Binaries\Win64\ue4ss\UE4SS.dll` | UE4SS 本体 |
| `HLL\Binaries\Win64\ue4ss\UE4SS-settings.ini` | UE4SS 配置 |
| `HLL\Binaries\Win64\ue4ss\Mods\mods.txt` | 模组加载列表 |
| `HLL\Binaries\Win64\ue4ss\Mods\HLLoffline_start\Scripts\main.lua` | 模组主脚本 |
| `HLL\Binaries\Win64\ue4ss\Mods\shared\` | UE4SS 共享库 |

游戏本体不在压缩包里。

## 注意

- 只建议离线 / 本地使用；线上服务器和 EOS 在线功能没有接通。
- EAC 被跳过，官方服务器相关的反作弊功能不可用。
- 启动器带注入，有些杀毒软件会报毒，不放心就别用。
- 游戏更新后可能失效，先备份游戏目录。
- 仅支持 Windows + Steam 版。
- 如果根目录已经有别的 UE4SS 模组，别随便覆盖 `dwmapi.dll` 和 `ue4ss`，会影响到它们。

## 卸载

删掉这个包带进来的文件就行：

- `HLLoffline_start.exe`
- `HLL\Binaries\Win64\dwmapi.dll`
- `HLL\Binaries\Win64\ue4ss\`

如果你还有别的 UE4SS 模组，不要直接删整个 `ue4ss`，只删 `HLLoffline_start` 相关的文件和代理。

## Credits

- [UE4SS](https://github.com/UE4SS-RE/RE-UE4SS)
- [Frida](https://frida.re)
- [PyInstaller](https://pyinstaller.org)

写这个主要是给自己离线玩和测试用，不保证所有游戏版本都能跑。
