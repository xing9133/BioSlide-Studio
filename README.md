# BioSlide Studio — 科研数字切片工作站

**V0.8.4-dev3 · 开发预览，非正式发行版。** 科研用途，不用于临床诊断。

目标：普通科研人员免费、本地、CPU优先使用；原始切片只读。基本浏览、标注、调色及导出不依赖账号、付费AI或其他工作站。正式分发许可证和第三方依赖审计尚未完成，暂未正式发布EXE，可使用下方脚本本地打包。

## 快速开始

Windows 便携包：双击项目根目录 `build.bat` 自动安装打包依赖、生成 EXE 文件夹及 ZIP 并执行启动检查。详见 [Windows 一键打包](docs/BUILD-WINDOWS.md)。

OlyVIA：支持已验证的 VSI 内嵌多边形历史标注导入、手动刷新及实验性原生 VSI 副本回写，并提供首次打开荧光提亮及恢复 VSI 显示参数。详见 [OlyVIA 标注与显示](docs/OLYVIA-ROI-CN.md)。

Python 3.11+（建议使用独立虚拟环境）：
```
python -m venv .venv
# Windows PowerShell
.venv\Scripts\python.exe -m pip install -e ".[gui,tiled,openslide]"
.venv\Scripts\python.exe -m bioslide.viewer
```
VSI、Leica等格式额外安装 bioformats 依赖，并自行准备 Java 17 和官方 Bio-Formats JAR。TissueFAXS候选读取需要8.5+；目前8.3及8.5 Java回归已通过，真实TissueFAXS尚未验证。

## 工作流
打开切片 → 选择通道与调色 → 核对历史标注 → 手动选择ROI → 原始/展示图导出。可独立选择 Quant Pro、Adaptive Lab 定量，或 image-layout 科研组图；不自动切换算法，无机制图模块。项目支持恢复快照、几何测量及结果引用。

## 已验证与限制
- 公开SVS、VSI/ETS真实样本读取通过；TIFF/OME-TIFF/BigTIFF集成通过。
- 双引擎实际算法交接和结果恢复已通过；真实荧光组织准确性尚未验收。
- image-layout真实浏览器联动及公开SVS全景/局部标尺验证已通过。
- Real MRXS reading and embedded CaseViewer polygon preview/import are validated on the local model (18) IFI204+IBA1 slide; native writeback still requires the experimental SSI-to-new-copy workflow.
- V0.8.0四套回归通过；V0.8.1大型切片合成压力测试通过；V0.8.2导出及归档保护回归通过；V0.8.3取消导出与读图互斥修复待验收。CPU microbenchmark不等于真实切片浏览帧率。

## 文档
[路线](docs/ROADMAP.md) · [ROI](docs/STAGE5.md) · [调色](docs/STAGE4.md) · [项目](docs/PROJECT-ARCHIVE.md) · [定量](docs/ANALYSIS-BRIDGE.md) · [组图](docs/IMAGE-LAYOUT-BRIDGE.md) · [特殊格式](docs/VENDOR-PROJECTS.md) · [MRXS](docs/MRXS-VALIDATION.md) · [SSI](docs/SSI-VALIDATION.md)

未发表图像及患者资料请留在本机。公开仓库不代表自动获得第三方素材或软件分发授权。

V0.8.4新增按需显示ROI参数与本切片实验组复用；切换切片时新组别清空，避免误标。Stage 9.5 基础回归和三工作站综合测试已通过（e798082）；物理Windows及真实厂商切片验证仍待完成。

## 中文使用手册与交付审核

- [中文图文使用手册（Stage 9.6，示意图初版）](docs/USER-MANUAL-CN.md)
- [安装环境与授权预审（Stage 9.7，尚未正式放行）](docs/INSTALL-LICENSE-REVIEW-CN.md)
- [Stage 9.5 基础回归](https://github.com/xing9133/BioSlide-Studio/actions/runs/49512848928) · [三工作站综合测试](https://github.com/xing9133/BioSlide-Studio/actions/runs/49512848935)

### Stage 9.6.1：中文 PDF 图文说明书

[真实 Qt 截图及 PDF 构建成功记录](https://github.com/xing9133/BioSlide-Studio/actions/runs/49547905993) · [PDF 与原始截图资料包（Actions artifact）](https://github.com/xing9133/BioSlide-Studio/actions/runs/49547905993/artifacts/16882328953)。22 页 PDF、20 张实际运行截图（19 张纳入 PDF），构建基线 f25d9ba。截图来自 Linux Qt offscreen 环境；荧光为合成演示图，SVS 为公开 CC0 样本。非真实 Windows 电脑验收，不代表真实荧光分割准确性或厂商双向迁移验证。Actions 产物受 GitHub 保留期限限制，可通过 Chinese illustrated PDF manual 工作流重新生成。
