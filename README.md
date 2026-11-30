# 阴阳师工作台

Windows 桌面工具，支持契灵、超鬼王、御魂副本、觉醒副本和英杰。工作台按所选玩法识别游戏画面并操作窗口。

## 安装与启动

1. 安装 64 位 Python 3.10、3.11 或 3.12（可与 3.14 共存），包含 Tcl/Tk，并启用 Python Launcher 或将 Python 加入 PATH。
2. 下载并解压整个项目，双击 **install.bat**。已有的不兼容 .venv 会自动改名备份。首次安装需要联网，脚本会在项目下创建 .venv，安装依赖并检查 OCR 能否启动。
3. 看到 Installation complete 后，双击 **start_windows.bat**。如果游戏以管理员身份运行，可使用 **start_yys_admin.bat**。
4. 打开游戏，在工作台选择玩法和目标窗口。使用专版后台模式时请保持游戏窗口展开。契灵使用普通 MuMu 模拟器时，在「设备管理」设置本机 ADB 路径和实例端口。

## 玩法说明

- [契灵单人和双人流程](README-Spirit-Special.md)
- [超鬼王双账号与疲劳规则](BOSS-README.md)
- [协作悬赏弹窗处理](WINDOW-GUARD-README.md)

用户配置、备注和诊断记录位于 %LOCALAPPDATA%\YYSWorkbench。
旧版「绘卷」「版本活动」如果已有备注或自定义插件，仍可从侧栏打开。

## 运行测试

在项目根目录运行 `.venv\Scripts\python.exe -m unittest discover -s tests`。

