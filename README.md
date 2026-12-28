# HLL_Offline

**语言 / Language:** [简体中文](README.md) | [English](README.en.md)

给《Hell Let Loose》用的离线启动包，同时支持 **Steam 版** 和 **Epic Games Store 版**。运行时文件（UE4SS、`HLL_Offline` 模组等）放进对应游戏根目录后，**同一个 `HLLoffline_start.exe` 可以放在任意位置**，启动时会自动检测 Steam/Epic；两个平台都装时会让你选择。账号不写死：Steam 模式读取当前登录的 Steam 账号，Epic 模式使用 Epic Games Launcher 当前登录的账号。

当前版本：b0.2。作者：9920184。

## 能做什么

- 接管游戏主程序，不走 `Launch_HLL.exe` 的 EAC 启动流程
- Steam 模式按当前 Steam 登录账号生成对应的本地 EOS 身份
- Epic 模式通过 Epic Games Launcher 当前账号启动，并在启动阶段临时接管 `Launch_HLL.exe`
- 用 UE4SS 加载 `HLL_Offline` 模组
- 模组提供离线服务器列表和本地 AI，自己开图玩、测试都够用
- 启动器做成了单个 exe，不用另装 Python / Frida

## 单文件启动器

- 只需要保留一份 `HLLoffline_start.exe`，不需要给两个游戏目录各复制一份。
- 启动时自动扫描 Steam 库和 Epic 安装记录；同时存在时会列出编号让你选择。
- 可以用 `HLLoffline_start.exe --steam` 或 `HLLoffline_start.exe --epic` 跳过选择，直接指定平台。
- 运行时文件仍分别放在 Steam 和 Epic 游戏根目录，启动器只负责启动。
- 启动时会检查所选游戏目录的运行时文件，缺少会直接报错。
- 两个平台同时安装时，每次启动都需要选择平台；不想每次选就用上面的参数指定。

## 使用前

- Windows 10 / 11
- Steam 版或 Epic Games Store 版《Hell Let Loose》
- 对应平台已登录，并且是你要用的账号
- Epic 模式需要 Epic Games Launcher 正在运行并登录

## 使用

1. 从 Releases 下载 `HLL_Offline.zip`。
2. 解压后把 `HLL\` 运行时文件放进要玩的游戏根目录；两个平台都玩就两边都放一份。`HLLoffline_start.exe` 只保留一份，放哪里都行。
3. 运行 `HLLoffline_start.exe`；检测到两个平台时按提示选择编号（也可以用 `--steam` / `--epic` 直接指定）。
4. 启动器的黑窗口别关，游戏退出后它会自己结束。
5. 启动画面出现后按任意键或点击继续一次。

## 账号

- **Steam**：启动时读取当前 Steam 登录状态，用当前账号生成一个本地身份。换账号后重新运行即可，不需要改配置。
- **Epic**：启动时通过 Epic Games Launcher 的协议拿当前登录账号的登录信息，再交给游戏。启动器不填写、不保存账号密码，也不写死任何人的 Epic 账号。

Epic 模式会在游戏目录里临时写入 `Launch_HLL.exe`，并在游戏退出后恢复官方文件。请保持 `HLLoffline_start.exe` 的黑色窗口直到游戏退出。如果中途强制关掉黑窗口而备份还在，可以运行 `HLLoffline_start.exe --restore` 恢复官方 `Launch_HLL.exe`。

## 包里有什么

| 路径 | 用途 |
| --- | --- |
| `HLLoffline_start.exe` | 双平台启动器 |
| `HLL\Binaries\Win64\dwmapi.dll` | UE4SS 注入代理 |
| `HLL\Binaries\Win64\ue4ss\UE4SS.dll` | UE4SS 本体 |
| `HLL\Binaries\Win64\ue4ss\UE4SS-settings.ini` | UE4SS 配置 |
| `HLL\Binaries\Win64\ue4ss\Mods\mods.txt` | 模组加载列表 |
| `HLL\Binaries\Win64\ue4ss\Mods\HLL_Offline\Scripts\main.lua` | 模组主脚本 |
| `HLL\Binaries\Win64\ue4ss\Mods\shared\` | UE4SS 共享库 |

游戏本体不在压缩包里。启动器 exe 可以只保留一份；两个平台都玩时，`HLL\` 运行时文件各放一份，exe 共用。Epic 模式下，`Launch_HLL.exe` 的官方文件会在运行期间临时备份为 `Launch_HLL.exe.official`，退出游戏后自动恢复并删除备份。

## 开发

源码只有 `source/HLLoffline_start.py`、`source/HLLoffline_start.js`、`source/HLLoffline_start_epic.js`、`source/version_info.txt` 和 `mod/HLL_Offline/Scripts/main.lua`。构建时需要 PyInstaller 和 Frida：

```powershell
python -m PyInstaller --noconfirm --clean --onefile --console --name HLLoffline_start --collect-all frida `
  --version-file version_info.txt `
  --add-data "HLLoffline_start.js;." --add-data "HLLoffline_start_epic.js;." HLLoffline_start.py
```

`version_info.txt` 会把 exe 文件属性里的 FileVersion / ProductVersion 写成 `b0.2`，把作者信息（CompanyName / LegalCopyright / Author）写成 `9920184`，启动器在控制台开头也会打印 `HLLoffline_start b0.2`。

## 注意

- 只建议离线 / 本地使用；线上服务器和 EOS 在线功能没有接通。
- EAC 被跳过，官方服务器相关的反作弊功能不可用。
- 启动器带注入，有些杀毒软件会报毒，不放心就别用。
- 游戏更新后可能失效，先备份游戏目录。
- 如果根目录已经有别的 UE4SS 模组，别随便覆盖 `dwmapi.dll` 和 `ue4ss`，会影响到它们。

## 卸载

删掉这个包带进来的文件就行：

- `HLLoffline_start.exe`
- `HLL\Binaries\Win64\dwmapi.dll`
- `HLL\Binaries\Win64\ue4ss\`

如果你还有别的 UE4SS 模组，不要直接删整个 `ue4ss`，只删 `HLL_Offline` 相关的文件和代理。

## 更新记录

### b0.2

- 启动器合并为一个 exe，可放在任意位置，自动识别 Steam/Epic；两个平台都存在时支持 1/2 选择，也可用 `--steam` / `--epic` 直接指定。
- 启动器会分别检查所选游戏目录的运行时文件，并支持用 `--restore` 恢复检测到的 Epic 官方 `Launch_HLL.exe`。
- exe 的 FileVersion / ProductVersion 为 `b0.2`，作者信息（CompanyName / LegalCopyright / Author）为 `9920184`。
- README 增加 English 版本：[README.en.md](README.en.md)。

## Credits

- [UE4SS](https://github.com/UE4SS-RE/RE-UE4SS)
- [Frida](https://frida.re)
- [PyInstaller](https://pyinstaller.org)

写这个主要是给自己离线玩和测试用，不保证所有游戏版本都能跑。
