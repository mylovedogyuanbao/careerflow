"""把 01～04 四章 Markdown 合成为大赛模板格式的《项目计划书》Word 文档。

步骤：
1. 用 tools/figures.py 重新生成 图/ 下的 SVG，再用本机 Chrome 无头模式渲染成高分辨率 PNG；
2. pandoc 以大赛模板为样式参考，把正文转成 docx（"![图 x-x 标题](图/x.svg)" 成为图片 + 图下居中的图题）；
3. 以模板为底：填写封面、修订历史，保留目录域，删去模板示例正文，再接上正文；图片与图题居中、不分页。

用法：
    python tools/build_plan.py --template <项目计划书模板.docx> \
        --out 提交材料/项目计划书.docx [--version V1.0] [--date 2026-12-28]
依赖：pandoc、Google Chrome、python-docx、docxcompose、Pillow。
生成后在 Word 里打开，目录上右键"更新域"（或更新整个目录）刷新页码并保存；用 Word 保存后再跑一次 scrub_core（见文末），
免得 Word 写入本机用户名。
"""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import re
import subprocess
import tempfile
from pathlib import Path

from docx import Document
from docxcompose.composer import Composer
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
CHAPTERS = ["01-项目概述.md", "02-技术方案.md", "03-项目计划.md", "04-总结与展望.md"]
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

SCALE = 3  # 渲染倍率：840 像素宽的图约 2500 像素，按版心宽插入约 430 dpi


def render_svg(svg: Path, out: Path) -> None:
    m = re.search(r'width="([\d.]+)" height="([\d.]+)"', svg.read_text(encoding="utf-8"))
    w, h = int(float(m[1])), int(float(m[2]))
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--force-device-scale-factor={SCALE}",
                    f"--window-size={w},{h}", f"--screenshot={out}", svg.resolve().as_uri()],
                   check=True, capture_output=True, timeout=120)
    im = Image.open(out).convert("RGB")
    im.crop((0, 0, w * SCALE, h * SCALE)).save(out, dpi=(300, 300))


def build_markdown(tmp: Path) -> Path:
    import figures  # noqa: PLC0415  同目录脚本：先重新生成 SVG
    figures.main()
    parts, n = [], 0
    for ch in CHAPTERS:
        text = (ROOT / ch).read_text(encoding="utf-8")

        def repl(m: re.Match) -> str:
            nonlocal n
            n += 1
            png = tmp / f"fig{n}.png"
            render_svg(ROOT / m.group(2), png)
            return f"![{m.group(1)}]({png}){{width=100%}}"

        text = re.sub(r"!\[([^\]]*)\]\((图/[^)]+\.svg)\)", repl, text)
        parts.append(text.strip())
    md = tmp / "plan.md"
    md.write_text("\n\n".join(parts) + "\n", encoding="utf-8")
    print(f"渲染图 {n} 张")
    return md


def strip_heading_numbers(md: Path) -> None:
    """模板的标题样式自带编号时，去掉 Markdown 里手写的"1.2.3 "前缀，避免重复。"""
    text = md.read_text(encoding="utf-8")
    text = re.sub(r"^(#{1,4}) \d+(\.\d+)* ", r"\1 ", text, flags=re.M)
    md.write_text(text, encoding="utf-8")


def heading_numbered(template: Path) -> bool:
    doc = Document(str(template))
    st = doc.styles["Heading 1"] if "Heading 1" in [s.name for s in doc.styles] else None
    if st is None:
        return False
    return st.element.find(".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}numPr") is not None


def cover(template: Path, version: str, date: str, tmp: Path) -> Path:
    doc = Document(str(template))
    body = doc.element.body
    fill = {"[项目名称]": "应约", "[Project Name]": "YingYue", "[Version Number]": version, "[YYYY-MM-DD]": date}
    for p in doc.paragraphs:
        full = "".join(r.text for r in p.runs)
        if full.strip() in ("[项目LOGO]", "[Team LOGO]"):
            for r in p.runs:
                r.text = ""
            continue
        for k, v in fill.items():
            if k in full:
                p.runs[0].text = full.replace(k, v)
                for r in p.runs[1:]:
                    r.text = ""
                full = p.runs[0].text
    # 修订历史第一行
    for t in doc.tables:
        if "修订原因" in t.rows[0].cells[1].text and len(t.rows) > 1:
            vals = ["1", "初赛提交", version, "应约项目组", date, ""]
            for c, v in zip(t.rows[1].cells, vals):
                c.paragraphs[0].text = v
            break
    # 删除"文档修订历史"表格之后的模板示例正文（保留其后的分节符）
    hist = None
    for t in doc.tables:
        if "修订原因" in t.rows[0].cells[1].text:
            hist = t._tbl
    started = False
    for el in list(body):
        if el is hist:
            started = True
            continue
        if started and not el.tag.endswith("sectPr"):
            body.remove(el)
    out = tmp / "cover.docx"
    doc.save(str(out))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--template", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=ROOT / "提交材料" / "项目计划书.docx")
    ap.add_argument("--version", default="V1.0")
    ap.add_argument("--date", default=dt.date.today().isoformat())
    a = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="plan-"))
    md = build_markdown(tmp)
    if heading_numbered(a.template):
        strip_heading_numbers(md)
    body = tmp / "body.docx"
    subprocess.run(["pandoc", str(md), "-f", "markdown+pipe_tables+east_asian_line_breaks", "-o", str(body),
                    f"--reference-doc={a.template}", f"--resource-path={ROOT}"], check=True)
    base = Document(str(cover(a.template, a.version, a.date, tmp)))
    # 正文另起一页
    from docx.enum.text import WD_BREAK
    base.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    comp = Composer(base)
    comp.append(Document(str(body)))
    a.out.parent.mkdir(parents=True, exist_ok=True)
    comp.save(str(a.out))
    polish(a.out)
    scrub_core(a.out)
    print(f"已生成 {a.out}（打开后在目录上右键“更新域”刷新页码）")


W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
PLACEHOLDERS = {"[TEAMNAME]": "应约项目组", "[Team Name]": "应约项目组", "项目名称": "应约"}


def polish(path: Path) -> None:
    """统一排版：图与图题居中、表格统一样式、填写页眉与封面占位、删除模板批注。"""
    doc = Document(str(path))
    fill_placeholders(doc)
    drop_comments(doc)
    width = doc.sections[-1].page_width - doc.sections[-1].left_margin - doc.sections[-1].right_margin
    for t in doc.tables:
        if "修订原因" not in t.rows[0].cells[min(1, len(t.columns) - 1)].text:
            style_table(t, int(width / 635))  # EMU → twip
    center_figures(doc)
    unify_body(doc)
    doc.save(str(path))


def unify_body(doc) -> None:
    """正文统一为五号字、1.3 倍行距：pandoc 把标题后的第一段标成模板里没有的"First Paragraph"（落到 Normal，10.5 磅），
    其余段落是 Body Text（模板里 12 磅），同一章里字号忽大忽小。这里把两者统一，并让表格后的正文与表格隔开一点。"""
    from docx.oxml.ns import qn
    from docx.shared import Pt
    from docx.text.paragraph import Paragraph
    bt = doc.styles["Body Text"]
    bt.font.size = Pt(10.5)
    bt.paragraph_format.line_spacing = 1.3
    bt.paragraph_format.space_before, bt.paragraph_format.space_after = Pt(0), Pt(4)
    body = doc.element.body
    started = False
    for el in body.iterchildren():
        if el.tag == qn("w:p"):
            p = Paragraph(el, doc._body)
            if p.style.name.startswith("Heading 1"):
                started = True  # 正文从第 1 章开始；封面、目录、修订历史不动
            if not started or p.style.name != "Normal" or not p.text.strip():
                continue
            if el.xpath("./w:pPr/w:numPr"):  # 列表项保留列表缩进，只对齐行距
                p.paragraph_format.line_spacing = 1.3
                p.paragraph_format.space_after = Pt(2)
                continue
            if el.xpath(".//w:drawing") or re.match(r"^图 \d+-\d+ ", p.text):
                continue
            p.style = bt
        elif el.tag == qn("w:tbl"):
            nxt = el.getnext()
            if nxt is not None and nxt.tag == qn("w:p"):
                Paragraph(nxt, doc._body).paragraph_format.space_before = Pt(6)


def fill_placeholders(doc) -> None:
    from docx.oxml.ns import qn
    from docx.text.paragraph import Paragraph
    paras = [Paragraph(e, doc._body) for e in doc.element.body.iter(qn("w:p"))]  # 含封面文本框里的段落
    for s in doc.sections:
        for hf in (s.header, s.first_page_header, s.even_page_header, s.footer, s.first_page_footer, s.even_page_footer):
            if not hf.is_linked_to_previous:  # 只改已有的页眉页脚，不新建
                paras += hf.paragraphs
    for p in paras:
        full = "".join(r.text for r in p.runs)
        new = full
        for k, v in PLACEHOLDERS.items():
            if k == "项目名称" and not full.lstrip().startswith("项目名称"):
                continue  # 只改页眉左侧的"项目名称"
            new = new.replace(k, v)
        new = new.replace("SWC2027 -", "SWC2027-")
        if new != full and p.runs:
            p.runs[0].text = new
            for r in p.runs[1:]:
                r.text = ""


def drop_comments(doc) -> None:
    """模板里的"提示"批注和模板作者的批注一律删除（连同批注人信息），提交稿不带批注。"""
    from docx.oxml.ns import qn
    body = doc.element.body
    for tag in ("w:commentRangeStart", "w:commentRangeEnd"):
        for el in list(body.iter(qn(tag))):
            el.getparent().remove(el)
    for ref in list(body.iter(qn("w:commentReference"))):
        run = ref.getparent()
        run.getparent().remove(run)
    for rid, rel in list(doc.part.rels.items()):
        if rel.reltype.rsplit("/", 1)[-1] in ("comments", "commentsExtended", "commentsIds", "commentsExtensible", "people"):
            doc.part.drop_rel(rid)


def style_table(t, total: int) -> None:
    """三线表风格：上下粗线、表头下细线、行间浅色细线，无竖线；表头浅底加粗；按内容长短分配列宽。"""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt

    def el(tag, **attrs):
        e = OxmlElement(tag)
        for k, v in attrs.items():
            e.set(qn(k), str(v))
        return e

    tbl = t._tbl
    pr = tbl.tblPr
    for tag in ("w:tblBorders", "w:tblW", "w:tblLayout", "w:jc", "w:tblCellMar", "w:tblStyle"):
        for old in pr.findall(qn(tag)):
            pr.remove(old)
    pr.append(el("w:tblW", **{"w:w": total, "w:type": "dxa"}))
    pr.append(el("w:jc", **{"w:val": "center"}))
    borders = el("w:tblBorders")
    for side, sz, color in (("top", 12, "333333"), ("left", 0, "auto"), ("bottom", 12, "333333"), ("right", 0, "auto"),
                            ("insideH", 4, "C8CFD8"), ("insideV", 0, "auto")):
        borders.append(el(f"w:{side}", **{"w:val": "single" if sz else "nil", "w:sz": sz, "w:space": 0, "w:color": color}))
    pr.append(borders)
    pr.append(el("w:tblLayout", **{"w:type": "fixed"}))
    mar = el("w:tblCellMar")
    for side, v in (("top", 40), ("left", 90), ("bottom", 40), ("right", 90)):
        mar.append(el(f"w:{side}", **{"w:w": v, "w:type": "dxa"}))
    pr.append(mar)
    # 列宽：按每列内容长度（截到 36 字）分配，表头字数决定下限
    n = len(t.columns)
    rows = t.rows
    lens = [[len(c.text.strip()) for c in r.cells] for r in rows]
    weight = []
    for j in range(n):
        body = sorted(min(r[j], 36) for r in lens[1:]) or [0]
        typical = body[int(len(body) * 0.8) - 1 if len(body) > 1 else 0]
        weight.append(max(typical, lens[0][j] + 1, 3))
    # 下限：表头字数与该列最长内容（最多 6 字）取大，保证短词不被拆成一字一行；9 磅字约 180 twip，另加左右边距
    floor = [max(lens[0][j], min(max(r[j] for r in lens), 6), 2) * 185 + 200 for j in range(n)]
    w = [total * x / sum(weight) for x in weight]
    for _ in range(3):  # 太窄的列抬到下限，从宽列里扣
        short = [j for j in range(n) if w[j] < floor[j]]
        if not short:
            break
        need = sum(floor[j] - w[j] for j in short)
        rich = [j for j in range(n) if j not in short]
        pool = sum(w[j] for j in rich)
        for j in short:
            w[j] = floor[j]
        for j in rich:
            w[j] -= need * w[j] / pool
    w = [int(x) for x in w]
    w[-1] += total - sum(w)
    grid = tbl.tblGrid
    for j, gc in enumerate(grid.findall(qn("w:gridCol"))):
        gc.set(qn("w:w"), str(w[j]))
    for i, r in enumerate(rows):
        trpr = r._tr.get_or_add_trPr()
        trpr.append(el("w:cantSplit"))  # 一行不拆到两页
        if i == 0:
            trpr.append(el("w:tblHeader"))  # 跨页重复表头
        for j, c in enumerate(r.cells[:n]):
            tcpr = c._tc.get_or_add_tcPr()
            for old in tcpr.findall(qn("w:tcW")):
                tcpr.remove(old)
            tcpr.insert(0, el("w:tcW", **{"w:w": w[j], "w:type": "dxa"}))
            if i == 0:
                tcpr.append(el("w:shd", **{"w:val": "clear", "w:color": "auto", "w:fill": "EEF2F6"}))
                tcpr.append(el("w:tcBorders"))
                tcpr[-1].append(el("w:bottom", **{"w:val": "single", "w:sz": 6, "w:space": 0, "w:color": "333333"}))
            for p in c.paragraphs:
                pf = p.paragraph_format
                pf.first_line_indent = Pt(0)
                pf.left_indent = Pt(0)
                pf.space_before, pf.space_after = Pt(1), Pt(1)
                pf.line_spacing = 1.15
                if i == 0:
                    pf.keep_with_next = True  # 表头不单独留在页底
                for run in p.runs:
                    run.font.size = Pt(9)
                    if i == 0:
                        run.font.bold = True


def center_figures(doc) -> None:
    """图片段落与图题居中；图片与图题不拆到两页。"""
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt
    for p in doc.paragraphs:
        has_pic = bool(p._p.xpath(".//w:drawing"))
        is_cap = p.style.name in ("Image Caption", "Caption") or re.match(r"^图 \d+-\d+ ", p.text or "")
        if has_pic or is_cap:
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            pf = p.paragraph_format
            pf.first_line_indent = Pt(0)
            pf.left_indent = Pt(0)
            pf.keep_together = True
        if has_pic:
            p.paragraph_format.keep_with_next = True
            p.paragraph_format.space_before = Pt(6)
        if is_cap and not has_pic:
            p.paragraph_format.space_after = Pt(10)
            for r in p.runs:
                r.font.size = Pt(10)
                r.font.italic = False


def scrub_core(path: Path) -> None:
    """匿名评审：重写 docProps/core.xml，不留模板或本机的作者信息。"""
    import zipfile
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    core = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:dcmitype="http://purl.org/dc/dcmitype/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            '<dc:title>应约 项目计划书</dc:title><dc:creator>应约项目组</dc:creator>'
            '<cp:lastModifiedBy>应约项目组</cp:lastModifiedBy><cp:revision>1</cp:revision>'
            f'<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created>'
            f'<dcterms:modified xsi:type="dcterms:W3CDTF">{now}</dcterms:modified></cp:coreProperties>')
    tmp = path.with_suffix(".tmp")
    with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = core.encode() if item.filename == "docProps/core.xml" else zin.read(item.filename)
            if item.filename == "docProps/app.xml":
                data = re.sub(rb"<Company>.*?</Company>", b"<Company></Company>", data)
                data = re.sub(rb"<Manager>.*?</Manager>", b"", data)
            zout.writestr(item, data)
    tmp.replace(path)


if __name__ == "__main__":
    main()
