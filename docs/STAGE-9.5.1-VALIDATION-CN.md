# Stage 9.5.1 功能冻结前验收记录（2026-12-15）

本阶段不新增科研功能；只修复缺陷、完善测试与交付。当前尚非正式发布验收。

## 已核实的云端结果

- [布局修复 5384d62](https://github.com/xing9133/BioSlide-Studio/actions/runs/49560439079)：Windows/Linux GUI 成功。原失败项保留。
- [导出界面 0ca1ca7](https://github.com/xing9133/BioSlide-Studio/actions/runs/49560638872)：两平台各 51 项 GUI 测试通过，Windows 88.13 s、Linux 67.22 s（测试总耗时，非软件启动时间）。
- 同次合成大切片 100000×80000、64 次导航交互：Windows 3.088 s、Linux 2.751 s；两平台瓦片缓存峰值 4915200 bytes，最大单次 native region 131072 bytes。仅代表测试工作负载和瓦片缓存，不是 RSS、FPS 或真实设备速度。
- [导出像素/标尺/命名测试](https://github.com/xing9133/BioSlide-Studio/actions/runs/49560781594)：成功。
- [三工作站回归](https://github.com/xing9133/BioSlide-Studio/actions/runs/49560573495)：成功（现有桥接测试）。
- [中文 PDF](https://github.com/xing9133/BioSlide-Studio/actions/runs/49560769469)：成功（该提交版本，后续 UI/文档修改需再构建）。

## 本轮修改

- [待生效调色参数提交](https://github.com/xing9133/BioSlide-Studio/commit/a4c5cd0c041aee410afb0df46def1418a0ee0934)：锁定、对比、保存和正式导出前提交已排队的调色变化，关闭时停止预览定时器。
- [新增综合测试](https://github.com/xing9133/BioSlide-Studio/commit/def875c1c71f58f6138062528dec0c49e566ce95)：6张程序生成的实际双通道 uint16 OME-TIFF，24次打开，96次旋转/缩放组合，验证独立 ROI 和调色方案、旧 reader 关闭、缓存预算、导出预览与 PNG 像素一致、源 SHA256 不变及退出后文件重命名。另测试延迟滑条参数在锁定/对比/导出/切换时正确提交。
- [最新GUI](https://github.com/xing9133/BioSlide-Studio/actions/runs/49561388138)：提交时仍在运行，不提前宣称通过。

## 正式发布阻断项

1. 最新 GUI / foundation / tiled TIFF / Bio-Formats / 三工作站集成对同一候选提交重新核验。
2. 真实多通道大型荧光和 IHC，MRXS及厂商历史标注双向验证（VSI、SVS已有公开样本；不把程序生成的 OME-TIFF 称为真实组织）。
3. 无 GPU 的实体 Windows 笔记本验证实际内存 RSS、启动速度、连续浏览、缩放、退出；云端 offscreen 不代表实际桌面表现。
4. 最终截图与 PDF，Windows 安装启动流程，依赖与授权审核。未确定本项目许可证；暂不打包 EXE，不发布带第三方组件的安装包。
