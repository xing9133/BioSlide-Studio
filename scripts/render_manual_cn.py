"""Render the manual in a clean process, without importing Qt."""
from pathlib import Path
import os, json, re
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"manual-output"
SHOTS=OUT/"screenshots"
provenance=json.loads((OUT/"capture-provenance.json").read_text(encoding="utf-8"))
records=provenance["screenshots"]
# Use the existing reviewed manual as the textual basis. Insert only captured images.
import markdown
from weasyprint import HTML
from html import escape
src=(ROOT/"docs/USER-MANUAL-CN.md").read_text(encoding="utf-8")
src=src.replace("Stage 9.6｜","Stage 9.6.1｜")
src=src.replace("本手册的图为操作流程和界面结构示意，不是实际 Windows 截屏；真实厂商兼容性和物理电脑验收见末章。","本版附真实 BioSlide Studio Qt 界面截图，使用 GitHub Actions Linux 虚拟桌面运行。荧光截图为程序合成演示图，不是真实组织；公开 SVS 图如有附图则为 CC0 样本。不是物理 Windows 电脑验收。")
src=src.replace("本手册为源码对应的图文初版，尚待真实界面截屏和新手实机走查，不提供 EXE。","本手册附真实 Qt 界面截图，仍待普通 Windows 笔记本与新手实机走查，不提供 EXE。")
# Replace old text diagram; keep the explanatory flow in printable form.
src=re.sub(r"图 1：按当前 viewer.py 布局绘制的结构示意.*?"+r"\n"+chr(96)*3+r"text\n.*?\n"+chr(96)*3,"图 1：真实工作台截图见本章末。",src,flags=re.S)
flows=iter(["原始切片 → 原始位深 TIFF → 强度定量；原始切片 → 显示调色 → 展示图 → 论文组图。","核对历史 → 浏览组织 → 框选 ROI → 标注组别 → 检查 → 导出及保留清单。","核对 ROI → 手动选择 Quant Pro 或 Adaptive Lab → 独立参数及运行 → 结果与 Mask → BioSlide 读回核查。"])
src=re.sub(chr(96)*3+r"mermaid\n(.*?)\n"+chr(96)*3,lambda m:"\n\n**流程要点：** "+next(flows)+"\n\n",src,flags=re.S)
groups={
  1:[("01_start","首次启动界面")],
  2:[("25_compact_rail","紧凑左侧栏：单张切片的列表高度自适应"),("26_left_hidden","一键收起切片/导航栏，扩大中央画布"),("27_right_hidden","独立收起右侧参数区"),("02_preferences","快捷键与鼠标配置")],
  3:[("20_svs","真实公开 SVS 样本（CC0）：明场浏览")],
  4:[("21_rotation","拖动角度滑条后的视图旋转")],
  5:[("04_merge","真实多通道荧光工作台（合成演示数据）"),("05_single","单显 FITC 通道（合成演示数据）"),("06_color_menu","调色方案菜单"),("24_small_screen","1366×768 工作台：明场调色滑条"),("33_histogram","实际采样直方图与可拖动窗口"),("34_default_compare","默认窗口对比预览"),("35_color_lock","荧光参数锁定")],
  6:[("03_history","真实历史状态确认窗口"),("15_history_menu","标注交换菜单：厂商迁移仍须验证")],
  7:[("07_roi","手动 ROI、实验组及固定尺寸参数（合成演示数据）"),("22_roi_hover","固定 ROI 光标跟随预览（未写入档案）"),("28_direct_drag","固定ROI模式：按住框内直接拖动"),("29_drag_placed","松开鼠标完成移动，保留尺寸及角度"),("30_roi_handles","解锁后显示八个尺寸控制点及旋转柄"),("31_roi_multiselect","Ctrl多选真实画布和列表"),("32_batch_annotation","批量标注选择字段"),("08_export","高清 ROI 导出选项")],
  8:[("19_cross_slide","两张切片已独立选区后的批量导出窗口")],
  9:[("09_engine_config","独立工作站本机环境设置"),("10_quant","Quant Pro 定量交接窗口"),("11_adaptive","Adaptive Lab 定量交接窗口"),("14_analysis_menu","科研定量菜单"),("23_mask_opacity","Mask透明度实时滑条")],
  10:[("12_overview","全景、局部图及独立标尺设置"),("13_figure_menu","科研组图菜单")],
  11:[("16_project_menu","项目归档及恢复菜单"),("17_measure_menu","自由测量菜单")]
}
parts=re.split(r"(?m)(?=^## \d+\.)",src)
body=[]
for p in parts[1:]:
    chapter=int(re.match(r"## (\d+)\.",p).group(1))
    html=markdown.markdown(p,extensions=["tables","fenced_code"])
    body.append(f'<section id="chapter-{chapter}">'+html)
    for filename,caption in groups.get(chapter,[]):
        path=SHOTS/(filename+".png")
        if path.exists():
            body.append(f'<figure><img src="{path.as_uri()}"><figcaption>{escape(caption)} · 实际 Qt 截图</figcaption></figure>')
    body.append("</section>")
toc_items=[]
for p in parts[1:]:
    chapter,title=re.match(r"## (\d+)\. ([^\n]+)",p).groups()
    toc_items.append(f'<li><a href="#chapter-{chapter}">{escape(title)}</a></li>')
toc="".join(toc_items)
sha=os.getenv("GITHUB_SHA","local")[:12]
css="""
@page {size:A4; margin:17mm 17mm 18mm; @top-left {content:"BioSlide Studio  |  中文使用说明书";font-size:9pt;color:#64748b} @bottom-right {content:counter(page) " / " counter(pages);font-size:9pt;color:#64748b}}
@page :first {@top-left {content:none}}
html{font-family:"Noto Sans CJK SC",sans-serif;font-size:10.5pt;color:#1d2939;line-height:1.65}
h1,h2,h3{color:#163952;line-height:1.35;break-after:avoid} h2{font-size:20pt;border-bottom:2px solid #14877d;padding-bottom:3mm;margin-top:0} h3{font-size:14pt}
p{orphans:3;widows:3} a{color:#147c78;text-decoration:none} strong{color:#173d50}
section{break-before:page} figure{margin:5mm 0;break-inside:avoid;border:1px solid #d3dee4;padding:3mm;text-align:center} img{max-width:100%;max-height:145mm;width:auto;height:auto} figcaption{font-size:9pt;color:#526777;margin-top:2mm}
table{width:100%;border-collapse:collapse;font-size:9pt;margin:3mm 0;table-layout:fixed} td,th{border-bottom:1px solid #d8e1e7;padding:2mm;vertical-align:top;overflow-wrap:anywhere} th{background:#e6f2f2;color:#153f4d;text-align:left} tr{break-inside:avoid}
pre{background:#edf2f5;padding:3mm;font-size:8.5pt;white-space:pre-wrap;overflow-wrap:anywhere;break-inside:avoid} code{font-family:"Noto Sans Mono CJK SC",monospace;font-size:.9em;overflow-wrap:anywhere}
.cover{height:245mm;display:flex;flex-direction:column;justify-content:center;break-after:page} .kicker{letter-spacing:1px;color:#14877d;font-weight:bold} .cover h1{font-size:34pt;margin:3mm 0} .cover h2{font-size:23pt;border:none;color:#14877d} .meta{font-size:10pt;color:#526777;border-top:1px solid #bbcbd4;padding-top:5mm} .toc{break-after:page} .toc li{margin:2.2mm 0} .toc a::after{content:leader('.') target-counter(attr(href),page);color:#64748b}
"""
doc=f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>BioSlide Studio 中文使用说明书</title><style>{css}</style></head><body><div class="cover"><div class="kicker">RESEARCH IMAGING WORKSTATION · USER GUIDE</div><h1>BioSlide Studio</h1><h2>科研数字切片工作站<br>中文图文使用说明书</h2><p>从切片浏览、荧光调色、手动 ROI 到科研定量与组图</p><div class="meta">V0.8.4-dev0 · Stage 9.6.1<br>构建版本：{sha} · 真实 Qt 界面截取 {len(records)} 张<br>科研预览版，不用于临床诊断。<br>Linux 虚拟桌面截图；合成荧光演示非真实组织。<br>物理 Windows 和厂商兼容性仍待验收。</div></div><div class="toc"><h2>目录</h2><ol>{toc}</ol></div>{"".join(body)}</body></html>'
(OUT/"manual.html").write_text(doc,encoding="utf-8")
HTML(string=doc,base_url=str(OUT)).write_pdf(OUT/"BioSlide-Studio-User-Manual-CN.pdf")
print("Created PDF and",len(records),"real Qt captures")
