# Stage 7 — BioSlide Studio × image-layout
用户确认：仅联动 image-layout；不接入 VectorStudio Pro、ScieFig、机制图或 graphical abstract 生成。
参考仓库：xing9133/image-layout，核查版本 06cedea5ad37ea16e5162fcf9939a4a690862aab（2026-12-15）。独立 GPLv3 项目；不复制其源码至 BioSlide。
## 目标
BioSlide 负责已手选 ROI 的高清显示图及独立原始通道导出；image-layout 负责矩阵、分组、panel、自由组图和正式导出。Quant Pro 与 Adaptive Lab 继续独立，不引入其算法至组图。
## 最小接口（计划，尚未实现）
1. 从已有单切片或跨切片导出目录明确选择用于展示的 PNG/TIFF 图片。使用已有 manifest.json、batch_manifest.json、multi_slide_manifest.json，保持各自 ROI ID 和原始坐标、角度、通道、组别、显示参数及比例尺记录。
2. 生成独立的 figure-handoff JSON 清单及对应显示图片副本，文件相对路径、SHA256、图像尺寸、源 ROI、通道角色、已烙印标注和比例尺状态。原始位深图与显示图明确区分；不自动把显示图当原始强度数据。
3. image-layout 本机浏览器手动选择交接清单及文件（浏览器文件权限限制，不能自动读取任意本地路径）。核验文件完整性，允许用户手动确认行/列映射；同一 ROI 的单通道/Merge 放在一行的方案仅是默认建议。不同切片位置和尺寸不强制一致，不能根据文件名推断独立生物学重复。
4. 复用 image-layout 已有 matrix.html 导入和综合组图工作流；保留其原始素材记录。显示图若已嵌入比例尺，明确标记并避免重复绘制。全景定位图/局部放大可后续以明确坐标实现；不做机制图或矢量化。
5. 实际验收：多组 IF/IHC PNG 图，手动映射、图片可独立选择、尺寸与通道正确、来源追溯、完整图导出。不得宣称已符合特定期刊要求，需人工预检。CPU、离线、无 EXE 打包。
## 当前状态
跨切片导出已提交首版，常规自动化测试正在运行；image-layout 源码未修改，Stage 7 接收端及联动测试尚未完成。先验收基本导出，再开发最小接口；不扩展机制绘图。

## 0.7.0 first implementation
Use existing assay-matrix v1 JSON import rather than adding a new receiver. BioSlide menu 科研组图 selects prior export root (single/batch/multi-slide), explicitly selects IF or RGB and 1–12 ROI rows (max 96 cells). PNG only, identical channel aliases/order and merge membership, no automatic crop, contain mode; all display bytes embedded with hashes, 128 MiB total image budget. Separate bioslide-sources.json links matrix asset IDs to original export manifest, ROI, coordinates, settings and scale record. Image-layout original source tracking here refers to exported display PNG bytes, not microscope raw channels. Existing export manifests do not pin prior PNG hashes; digest computed at handoff. Scale drawing off initially to avoid duplicate bars, user must review. Sidecar must be retained separately; not automatically carried into resaved project. No mechanism graphics. New Python tests and pinned browser workflow submitted, not yet verified. image-layout repository unchanged. V0.6.6 foundation after optional dependency fix and earlier GUI/TIFF/Java passed.

## 0.7.1 overview + detail
V0.7.0 all five workflows passed, including actual pinned matrix and main editor browser roundtrip. New menu exports one active reviewed slide and 1–8 explicitly selected nonhistorical ROIs. Bounded pyramid level (16MP maximum decoded overview; longest side up to 3200), no view rotation/flip, no upsampling; Lanczos resize if needed. Mapping uses backend level downsample and actual output dimensions, rejects inconsistent coverage. Marked/clean overviews and individual local crops; local rotation uses existing nearest-neighbor policy. Current display recipe, no raw data changes. Separate footer scale bars, automatic 1/2/5 lengths or explicit micrometres (reject unfit), no fabricated calibration. Record ideal and rounded bar pixels; no overlay over tissue. Image-layout existing matrix JSON and separate provenance. Overview size capped, huge unpyramided files rejected. Footer is raster, not separately editable; localization boxes baked into marked version, clean overview also provided. Local display derivative only; not native intensity. New CI pending. No mechanism graphics or EXE.

Follow-up: corrected test expectation for selecting a level no coarser than the target resolution; actual browser workflow now also loads the calibrated overview/detail project. New results pending.

## 0.7.2 real SVS overview validation
0.7.1 corrected foundation and browser integration passed; earlier GUI/TIFF/Java on identical implementation passed. Extended pinned browser workflow with existing hash-checked public CMU-1-Small-Region.svs, 1200px overview, 200 μm overview bar, 25 μm local bar, compare unchanged RGB detail pixels to independent OpenSlide read, verify source hash, coordinate mapping and physical calibration, and import actual generated matrix into editable figure. Upload public test outputs for visual inspection. New run pending; not true fluorescent tissue accuracy validation or manual publication approval.
