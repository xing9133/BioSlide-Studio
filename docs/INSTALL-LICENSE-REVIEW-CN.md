# Stage 9.7 安装环境与授权预审（2026-12-15）

状态：初步审核，非正式分发许可结论。源码基线 e798082acb5ed242938bbd541d5c7b17467f42f3；未执行物理 Windows 安装，不打包 EXE。

## 环境

pyproject.toml 声明 Python >=3.11；推荐 64 位 3.11（CI 基线），独立 venv。基础依赖 numpy>=1.26,<3、tifffile>=2025.5.21,<2027、Pillow>=10,<14；GUI PySide6-Essentials>=6.7,<7；tiled zarr>=3,<4、imagecodecs>=2025.3.30,<2027；openslide-python>=1.4,<2、openslide-bin>=4,<5；Bio-Formats 可选 JPype1>=1.5,<2 和用户自行安装 Java 17 / 官方 JAR。测试 pytest>=8,<10。范围约束不是完整锁定的可复现环境，需在干净机记录实际解析结果及 wheel 哈希。

Windows 用户在项目根目录运行：
```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[gui,tiled,openslide]"
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pip freeze > local-environment.txt
.\.venv\Scripts\python.exe -m pip inspect > local-dependency-metadata.json
.\.venv\Scripts\python.exe -m bioslide.viewer
```
首次下载联网，核心离线使用。两个定量引擎独立安装。不得上传带私人路径的环境报告或未发表实验数据。生产环境不得直接追随所有依赖最新版本。

## 许可证风险清单

基线仓库树无根 LICENSE/COPYING，项目 metadata 未声明许可证。公开 GitHub 仓库不等于允许任意再分发。作者未明确授权前不代为指定项目许可证。

| 组件 | 上游初步信息 | 发布门槛 |
|---|---|---|
| BioSlide 本体 | 尚无明确根许可证 | 权利人确认源码所有权和许可证，新增准确文本 |
| PySide6-Essentials / Qt | LGPLv3、GPL 或商业选项 | 逐项核对实际 Qt 模块及适用条款、动态库替换、通知及源码义务 |
| OpenSlide Python / bin | Python LGPL 2.1；bin 含多个第三方原生组件 | 核查安装平台实际 wheel 全部 notices 与许可 |
| Bio-Formats | OME 官方说明部分 BSD，其他 GPL 或商业 | 即使用户单独下载 JAR 也不自动消除链接/分发义务；发布前确认 GPL 兼容方案或获得相应商业许可 |
| tifffile / imagecodecs | 上游项目 BSD-3-Clause；imagecodecs 包含第三方编解码库 | 实际版本及 wheel 的全部组件许可、专利/地区风险另查 |
| numpy / Pillow / zarr / JPype1 / pytest / setuptools | 已列出直接依赖，实际版本许可尚未逐一审核 | 提取安装后的依赖图和许可证，核验传递依赖和二进制组件 |
| Java | 依赖用户选择的实际 JDK 发行版 | 不分发，核对所选发行版条款 |
| image-layout / Quant Pro / Adaptive Lab | 独立进程或文件交换；image-layout 仓库文档记录 GPLv3 | 核实各自固定版本许可和桥接义务，不合并源码或捆绑安装 |
| SSI / CaseViewer / SaiViewer | 厂商软件和 API，权限取决于真实安装许可 | 不绕过授权、不复制厂商二进制、无明确许可不分发 |
| 样本 | SVS fixture CC0；VSI fixture CC BY 4.0（见 VENDOR-SAMPLES） | 留存来源/版本/署名；其他样本无明确许可不再分发 |

核对来源： https://www.openmicroscopy.org/licensing/ 、 https://pypi.org/project/PySide6-Essentials/ 、 https://pypi.org/project/openslide-python/ 、 https://pypi.org/project/openslide-bin/ 、 https://pypi.org/project/tifffile/ 、 https://pypi.org/project/imagecodecs/ 。项目直接依赖以 pyproject.toml 为准。此表不是完整 SBOM 或法律意见。若目标仍为免费开源且完整包含 Bio-Formats 集成，可优先评估 GPLv3 兼容方案；不自动替权利人选择许可证，也不保证所有依赖兼容。

## 物理 Windows 放行清单（未执行）

- [ ] 干净 Windows 10/11 64位、普通 CPU 笔记本，非管理员目录和中文路径安装；记录 Python、内存、分辨率、真实依赖版本、pip check。
- [ ] 1366x768 和常用 DPI 下窗口可缩放、拖动、关闭，参数区和侧栏可达。
- [ ] 合成演示、真实 SVS/VSI、不同场景/通道、取消导出与项目恢复。
- [ ] 用户真实荧光片（脱敏、授权）、MRXS/XLEF/TissueFAXS 按实际格式核对厂商显示、位置、位深和标尺；不可把测试合成图当真实组织。
- [ ] CaseViewer/SaiViewer 历史标注复制、导入及写回副本后读回；失败明确不支持对应版本。
- [ ] 两个独立定量引擎及 image-layout 分别联动；核对 Mask、来源和生物学准确性，独立记录。
- [ ] 完成项目许可、锁定版依赖及二进制 SBOM、第三方 notices、样本许可与安装发布审查。
- [ ] 图文手册补实际截图，并由初次使用人员走查。
- [ ] 上述关键失败不隐瞒、不标记正式发行版。

## 已有自动化证据

e798082 基础回归成功：https://github.com/xing9133/BioSlide-Studio/actions/runs/49512848928
实际算法接收/结果回读及组图浏览器集成成功：https://github.com/xing9133/BioSlide-Studio/actions/runs/49512848935
前一提交的 GUI/TIFF/Java 工作流成功，但与物理 Windows、实际厂商设备和真实荧光准确性验收不同。保留开发预览定位，不发布 EXE。
