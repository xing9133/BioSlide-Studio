# Windows 一键打包

在项目根目录双击 `build.bat`。需要 Windows x64、64 位 Python 3.11+，首次运行需要联网下载依赖。脚本自动创建独立的 `.venv-build` 环境，安装依赖，使用 PyInstaller 打包，并对生成的 EXE 执行 Qt 窗口、TIFF 读取及依赖加载检查。成功或失败后都会保留窗口，完整日志在根目录 `build-windows.log`。

产物：

- `dist/BioSlide-Studio-日期时间/BioSlide-Studio.exe`：双击启动。
- `dist/BioSlide-Studio-windows-x64-日期时间.zip`：便携压缩包，解压后运行，无需安装 Python。
- `dist/last-build.txt`：记录最近一次成功构建的 EXE 和 ZIP 完整路径。

请复制整个程序文件夹，EXE 依赖同目录的 `_internal`，不能单独复制 EXE。每次生成独立目录，避免正在运行的旧 EXE 阻止打包，不会自动关闭旧程序。命令行或自动化可使用 `build.bat --no-pause`，返回码 0 表示成功，1 表示失败。

包含 GUI、TIFF、压缩图像、OpenSlide、JPype 和官方 Bio-Formats 8.5.0 JAR，程序自动定位内置 JAR，无需每次选文件。首次构建若无缓存，会下载并校验官方 JAR；JAR 保留原始许可证与第三方声明，来源见产物内 `BIOFORMATS-NOTICE.txt`。Java 17+ 仍使用本机安装的运行环境，本版自动查找 Windows 常见安装目录；不内置 Java 或外部分析工作站。程序为科研开发预览版，打包成功不代表所有厂商切片均完成验证或已完成整体第三方分发授权审计。

打包环境固定使用 PySide6 6.8.3，以兼容本机 Windows 10；不修改项目日常开发环境。

若失败，请查看 `build-windows.log`。下载失败时检查网络后重新运行；Python 位数或版本不符时安装 64 位 Python 3.11+。依赖清单位于产物内 `build-dependencies.txt`，自动检查结果位于 `build-check.json`。
