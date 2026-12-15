# BioSlide Studio — 开发路线 V2.0

状态：规划阶段。以下均为计划功能，非已实现或已验证功能。科研用途，不用于临床诊断。

## 定位
独立、CPU 优先、离线优先的数字切片浏览与科研 ROI 提取工具。Windows 优先，后续评估 macOS/Linux。核心浏览、导出、测量功能计划免费使用。不依赖 image-layout、BioImage-Quant-Pro 或 BioImage-Adaptive-Lab 运行。

## 参考项目与授权
- SliceViewer: https://github.com/Cy0109cY/SliceViewer/blob/main/README.md （README blob 32ace0c4a08a39db5ecf154b38a91e08bd245bbf，2026-12-15 核查）。公开仓库仅提供下载与说明，不含源码。只参考公开描述的功能，独立实现，不复用其程序、专有素材或授权机制。
- Bio-Formats、OpenSlide、tifffile、SlideIO、QuPath：候选读取器及交互参考。先核查各依赖、样本及分发许可证；未核查前不复制第三方源码或发布安装包。
- PyQt6 为候选 GUI；需评估 GPL/商业授权与项目许可兼容性，亦评估 PySide6。最终许可暂未确定。

## 阶段及验收门槛
| 阶段 | 范围 | 验收 |
|---|---|---|
| 1 | Python 项目骨架、统一 reader API、Windows/Linux CI、授权清单、合成 fixture | CI 可重复运行，原始文件只读，后端可独立替换 |
| 2 | VSI/ETS、XLEF/XLIF/LOF/LIF 优先；SVS、NDPI、SCN、MRXS、TIFF/BigTIFF、OME-TIFF；后续 CZI、ND2、QPTIFF 等 | 每种格式独立报告真实公开样本、通道、位深、层级、坐标与失败原因；缺少关联文件明确报错 |
| 3 | 金字塔、按需瓦片、有限 LRU 缓存、缩略导航、缩放/拖动、可输入倍率、100% 像素显示、任意角度视图旋转、多文件/文件夹拖入、每文件独立状态、快捷键/鼠标自定义 | 原始坐标与屏幕坐标往返、内存预算、切片切换状态恢复、旋转和缩放回归 |
| 4 | 多通道显示/隐藏、通道名、灰度/伪彩色、自定义 LUT、窗口上下限、Gamma、自动拉伸、Merge；明场亮度/对比度、饱和度、色相、色温、色调、RGB、参数模板与同批同步 | 显示与原始数据隔离；同批显示参数锁定；显式选择 scene/Z/T；原始通道像素无损 |
| 5 | 矩形/多边形 ROI、固定像素或物理尺寸、旋转选区、批量提取、比例尺、原始单通道与 Merge 导出、PNG/JPEG/TIFF/BigTIFF、分块写入；距离/面积/周长、CSV；原始坐标及处理记录 | 原生位深/坐标/校准验证；旋转重采样显式记录；未校准时仅像素单位；大图输出不整图载入 |
| 6 | ROI 基础定量（阳性面积、MFI、细胞计数、IOD、共定位）及与 BioImage-Quant-Pro / BioImage-Adaptive-Lab 的独立标准文件接口（用户手动选定，不自动切换） | 原始通道分析、独立人工标注和对照工具比较；未验证算法不得宣称准确 |
| 7 | 全景+局部放大、定位框、单通道/Merge矩阵、比例尺、统一尺寸及 SVG/TIFF 输出；仅与 image-layout 独立衔接（不开发机制图、图形摘要或 VectorStudio Pro 联动） | 原图追溯、显示调整记录、比例尺和定位框一致 |
| 8 | 特殊格式：TissueFAXS aqproj（明场/偏振光、各扫描、拼接）、缺少 mrxs 索引但保留 Slidedat.ini/Data*.dat 的文件夹导入、VMS/VMU/BIF/SVSlide；性能及稳定性 | 专用样本与参考软件对照；缺元数据或不完整数据不静默猜测；无法合法可靠实现时注明不支持 |
| 9 | 真实样本全量回归、低内存 Windows 验收、中英文图文手册、可选安装包 | 物理 Windows 测试、许可证/依赖审计、明确限制；暂不提前打包 EXE |

## 科研完整性
- 源文件与关联文件只读。记录 reader 及版本、文件标识、scene/Z/T、通道、ROI 原始坐标、像素尺寸、层级、显示参数、输出变换。
- 原始数据导出与展示用渲染导出分离；任意角度导出如发生插值不得称为无损原始数据。
- 原始强度分析不使用伪彩色、自动拉伸或 JPEG；显示调节同批一致，禁止选择性修改。
- 真实样本仅用授权明确且无隐私的数据；不向公开仓库提交未发表图像、患者资料或密钥。
- 缺失物理校准不得生成虚构比例尺/倍率。不同 X/Y 像素尺寸分别处理。100% 显示定义为原图像素与设备像素对应，考虑 DPI。
- 真实数据性能与准确性不以合成测试代替；分别记录格式的“读取、浏览、ROI、通道、元数据、验证”状态。

## 初期优先级
优先 1–5：尤其 VSI/XLEF 和科研截图流程。高级自动定量、特殊格式及发布延后，避免与 BioImage-Quant-Pro、BioImage-Adaptive-Lab 重复开发。公开 CI 使用标准 CPU runner，网络样本测试可手动触发并限制体积、时间及并发。

2026-12-15 用户确认：跨切片导出为可选辅助，按每张切片已手工选择的ROI独立提取。Stage 7只对接 image-layout，取消其他组图/机制图项目联动。

Stage 7 接口范围见 [IMAGE-LAYOUT-BRIDGE.md](IMAGE-LAYOUT-BRIDGE.md)。

## 0.7.3 Stage 8.1 safety preflight
0.7.2 real SVS browser workflow passed, including 200 μm overview (162 px; rounding error 0.078%) and 25 μm detail (50 px; rounding error 0.20%), exact RGB comparison and unchanged source hash. GUI failed due to uninitialized external_read; fix submitted. MRXS standard same-name directory and Slidedat.ini preflight per https://openslide.org/formats/mirax/. Added bounded relative-path/size/mtime inventory and INI SHA256; not a full data-content hash or proprietary index validation. OpenSlide still decodes. Reject symlinks/reparse points, missing/oversized metadata and changed opening signature; SSI copy requires matching new backup and copied bundle fingerprint. Old MRXS project signatures cannot automatically rebind; local old records retained and block new empty archive. No missing-index reconstruction, TissueFAXS decoding or real CaseViewer/SaiViewer validation. Public MRXS archive listing not reachable through research tool; actual MRXS decoding pending accessible licensed sample. New tests synthetic filesystem fixtures only, CI pending.

0.7.4: TissueFAXS .aqproj/.tfcyto experimental route requires Bio-Formats 8.5+, existing 8.3 baseline retained. Leica/VSI/TissueFAXS reported-file identity and local acceptance script added. See [VENDOR-PROJECTS.md](VENDOR-PROJECTS.md). Real TissueFAXS/XLEF validation pending. 0.7.3 corrected foundation, GUI, TIFF, Java and public VSI/SVS tests passed.

0.8.0 Stage 9.1: freeze scope, offline CPU core, exact uint8/uint16 display fast paths, non-mutating paint cache reads, no-op display setting avoids invalidation, workspace quick actions and reversible compact layout. Separate descriptive preview benchmark, no FPS or total-RSS claim. Existing 8.3/8.5 CI passed, real TissueFAXS pending. No new algorithm or paid API. License/distribution review remains required before formal free release.

Stage 9.1 follow-up: ROI panel scrollable to avoid clipping on laptop displays; named toolbars allow deterministic workspace state restoration. Quick toolbar can be hidden from workspace menu. Physical 720p Windows validation remains pending.

0.8.1 Stage 9.2: keep decoder poll deadline during mouse moves; use existing same-epoch coarse tiles only as explicitly labeled transitional preview (no extra reads, no increased cache limit). Clear cache on source/display change as before. Add 100000×80000 synthetic multilevel CPU navigation stress, outstanding decoder epoch rejection, fallback and file switch tests. Report cache bytes and largest native region, not total process RSS; no physical laptop FPS claim. V0.8.0 all routine tests passed; GUI 30 each Windows/Linux. Windows 256² preview conversion speedup 1.25–14.35x; Linux 1.44–3.18x, microbenchmark only. New CI pending.

0.8.2 Stage 9.3: shared current-slide export preflight, source identity check before publishing single/batch ROI and analysis handoff, SHA256 recorded for newly exported display images and verified by image-layout, non-overwriting repeat-export directory suffix, explicit published-output/counter-failure warning, optimistic local ROI archive comparison before writes (not a cross-process transaction). New fault-injection tests and GUI archive conflict test pending. V0.8.1 four routine CIs passed; 33 GUI tests each, synthetic 80亿-pixel stress cache peak 4.69 MiB, no whole-process RSS claim.

0.8.3 Stage 9.3: cooperative modal cancellation for single/batch/multi-slide ROI, overview and analysis handoff; Esc and close request cancellation without releasing worker ownership, non-cancellable SSI tasks stay modal; late published output remains successful. Block programmatic file switch and main-window close during external read; restore decoder scheduling in finally. Batch ROI counter update emits one archive-save signal. Tests cover actual Qt timer responsiveness, late success, close/switch protection. Prior 0.8.2 routine and actual bridge tests passed. New CI pending; native decoder operations are not forcibly interrupted.

0.8.4 Stage 9.4: fixed-dimension controls appear only in fixed ROI mode, units explicit, history-preview controls only when preview exists, detailed ROI readout optional, counts for new/unexported/historical ROIs. New group entry clears on each slide attachment; explicit same-slide existing group selection/autocomplete, no filename inference or cross-slide default. History checks retained. Added GUI regression; CI pending. No new scientific algorithm or EXE.

Stage 9.5 combined acceptance: extend actual pinned-engine workflow with same-ROI raw/display equality, synthetic historical exclusion and measurement/project roundtrip, public SVS matching ROI figure/overview; import four generated matrices into actual image-layout editor and verify independent assets and saved display hashes. Synthetic native fluorescence is not biological validation, public SVS is not confirmed IHC stain, no manual journal layout or physical Windows validation. New workflow pending.
