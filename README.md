# 卡拉比丘账户切换器

Windows 上的非官方本机工具。先用官方启动器登录自己的账号，再用本工具保存当前登录态，之后可在已保存的档案之间切换。工具在本机复制和恢复登录文件，登录仍由官方启动器完成。

## 使用

1. 在 Windows 上运行 `CalabiYauSwitcher.exe`。打包版本会请求管理员权限。
2. 首次使用时确认检测到的游戏目录，或手动选择含有 `CalabiYau.exe` 的目录。
3. 用官方启动器登录，点「保存当前登录态」，给档案取一个容易辨认的名称。每个账号各保存一次。
4. 选中档案，点「切换并启动」。如启动器或游戏正在运行，工具会先询问是否结束它们。
5. 登录过期后，在官方启动器重新登录，再选中原档案，点「替换选中登录态」。档案名称和 ID 保留，保存时间与文件更新。

双击档案可切换并启动。右键菜单还提供仅切换、替换、重命名和删除。F5 刷新，F2 重命名，Delete 删除。

### 当前登录态

启动和刷新时，工具用 SHA-256 比较当前登录文件与已保存的快照。只有一份匹配时会显示档案名，多份匹配时会提示有歧义，文件变化、缺失或不可读时可能显示「未确认」。匹配只表示文件内容一致，登录是否有效由官方启动器判断。刷新会保留手动选择。

比较会区分可选文件是否存在，涵盖 SQLite 的 WAL，跳过会频繁变化的 SHM 索引。保存和切换仍按档案记录处理这些文件。切换前会备份当前文件，如遇写入或校验失败，会尝试回滚并显示结果。

## 档案与隐私

档案、回滚备份和设置保存在 `%LOCALAPPDATA%\CalabiYauSwitcher\`。新写入的档案元数据只记录 ID、名称和保存时间。旧档案仍可直接读取，重命名或重新保存时会改写为精简格式。快照、回滚备份和保存中途保留的备份仍包含登录凭证。

换电脑时只带程序，在新电脑上用官方启动器重新登录后再保存。请勿上传或分享本地档案、日志、配置和备份，截图前也请遮挡档案名和本机路径。使用前请核对游戏规则。

## 源码运行与打包

需要 Windows 及带 Tkinter 的 Python 3.10 或更高版本。源码运行和测试使用 Python 标准库。

```powershell
python run.py
```

在 PowerShell 中安装打包依赖并构建：

```powershell
python -m pip install -r requirements-build.txt
pwsh -File build.ps1
```

构建产物为 `dist\CalabiYauSwitcher.exe`。本项目打出的 x64 版本依赖 Microsoft Visual C++ 2015–2022 x64 运行库。

## 测试与预览

以下命令使用临时目录和模拟文件：

```powershell
python -m unittest discover -s tests -v
python tools/preview_ui.py --scale 1.5 --minimum --long --check-layout
```

运行 `python tools/preview_ui.py` 可打开模拟界面。`assets/` 提供运行与打包所需的图标，可用 `python tools/generate_assets.py` 从矢量定义重新生成。
