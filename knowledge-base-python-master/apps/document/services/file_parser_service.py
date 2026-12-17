"""文件解析服务 —— 将多种文档格式转换为 Markdown。

匹配 Java FileParserServiceImpl，提供：
- parse(file_bytes, extension) → Markdown 字符串
- is_supported(extension) → 是否支持该格式
- parse_pptx_slides(file_bytes) → PPTX 分页结构化数据（供幻灯片预览使用）

已支持的格式：
- **二进制文档**：pdf（pymupdf）、docx（python-docx）、xlsx（openpyxl）、
  pptx（内置 zipfile + XML 解析，无需额外依赖）
- **文本类**：txt / log / md / markdown 直接透传；
  csv / tsv 转为 Markdown 表格；json / xml / yaml / yml / toml / ini /
  properties 及常见源码后缀包成代码块；html / htm 转为 Markdown；rtf 去控制符

⚠️ 旧版二进制格式（.doc / .xls / .ppt，OLE2 复合文档）未支持：
   需要 antiword / xlrd / 类似库，当前运行环境未安装，解析时会抛出明确异常。

PDF 解析使用 pymupdf (fitz)，支持：
- 文本提取 + 字体样式分析（粗体/等宽）
- 标题检测（字号比率）
- 图片提取 → S3 上传 → ![](url) 内联
- 表格检测（pymupdf find_tables + X 间隙分析降级）
- 代码块检测（等宽字体 + 内容启发式）
- 段落边界检测（Y 间距 EMA）
- 列表规范化（• → -）
"""

from __future__ import annotations

import re
import io
import uuid
import os
from datetime import datetime, timezone
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from loguru import logger


class FileParserService:
    """文件解析服务 —— 与 Java FileParserServiceImpl 功能对齐。"""

    # 二进制文档格式（需要专门解析器）
    BINARY_EXTENSIONS = {"pdf", "docx", "xlsx", "pptx"}
    # 表格类文本格式（转为 Markdown 表格）
    TABULAR_EXTENSIONS = {"csv", "tsv"}
    # 直接透传的纯文本/Markdown
    PLAINTEXT_EXTENSIONS = {"txt", "log", "md", "markdown"}
    # HTML / RTF
    MARKUP_EXTENSIONS = {"html", "htm", "rtf"}
    # 结构化数据与源码（包成代码块）
    CODE_EXTENSIONS = {
        "json", "xml", "yaml", "yml", "toml", "ini", "conf", "properties",
        "py", "js", "ts", "tsx", "jsx", "java", "sql", "sh", "css", "vue",
        "go", "rs", "rb", "php", "c", "cpp", "h", "cs", "kt",
    }
    # 全部受支持扩展名
    SUPPORTED_EXTENSIONS = (
        BINARY_EXTENSIONS
        | TABULAR_EXTENSIONS
        | PLAINTEXT_EXTENSIONS
        | MARKUP_EXTENSIONS
        | CODE_EXTENSIONS
    )

    # ── 常量（匹配 Java 同名常量）──
    MIN_IMAGE_SIZE = 50  # 最小图片尺寸（像素），过滤图标/装饰
    TABLE_COLUMN_GAP = 12  # X 坐标间隙阈值（pt），超过视为列分隔
    CODE_BLOCK_MIN_LINES = 2  # 代码块最少连续行数

    # ── 代码行检测启发式 ──
    CODE_KEYWORDS_START = (
        "public ", "private ", "protected ", "class ", "interface ",
        "import ", "package ", "return ", "throw ", "def ", "async ",
    )
    CODE_KEYWORDS_INLINE = (
        "new", "if", "for", "while", "try", "catch", "throw", "throws",
        "extends", "implements", "elif", "else",
    )
    SQL_KEYWORDS = (
        "SELECT", "INSERT", "UPDATE", "DELETE", "CREATE", "ALTER", "DROP",
        "FROM", "WHERE", "ORDER BY", "GROUP BY", "HAVING", "JOIN",
        "LEFT JOIN", "RIGHT JOIN", "INNER JOIN",
    )

    # ── 公共接口 ──

    @staticmethod
    def is_supported(extension: str) -> bool:
        """检查文件扩展名是否受支持。"""
        return extension.lower().lstrip(".") in FileParserService.SUPPORTED_EXTENSIONS

    @staticmethod
    def parse(file_bytes: bytes, extension: str) -> str:
        """按扩展名派发解析器，返回 Markdown 字符串。

        对应 Java FileParserServiceImpl.parse()。
        """
        ext = extension.lower().lstrip(".")
        logger.info(f"文件解析开始：extension={ext}, size={len(file_bytes)}")

        if ext == "pdf":
            result = FileParserService._parse_pdf(file_bytes)
        elif ext == "docx":
            result = FileParserService._parse_docx(file_bytes)
        elif ext == "xlsx":
            result = FileParserService._parse_xlsx(file_bytes)
        elif ext == "pptx":
            result = FileParserService._parse_pptx(file_bytes)
        elif ext in FileParserService.TABULAR_EXTENSIONS:
            result = FileParserService._parse_tabular(file_bytes, ext)
        elif ext in FileParserService.PLAINTEXT_EXTENSIONS:
            result = FileParserService._decode_text(file_bytes)
        elif ext in ("html", "htm"):
            result = FileParserService._parse_html(file_bytes)
        elif ext == "rtf":
            result = FileParserService._parse_rtf(file_bytes)
        elif ext in FileParserService.CODE_EXTENSIONS:
            result = FileParserService._wrap_code_block(
                FileParserService._decode_text(file_bytes), ext
            )
        else:
            raise ValueError(f"不支持的文件格式: {ext}")

        logger.info(f"文件解析完成：extension={ext}, output_length={len(result)}")
        return result

    # ══════════════════════════════════════════════════════════════════════
    # PDF 解析
    # ══════════════════════════════════════════════════════════════════════

    @staticmethod
    def _parse_pdf(file_bytes: bytes) -> str:
        """将 PDF 文件解析为 Markdown。

        对应 Java parsePdf()：
        1. 提取并上传图片
        2. pymupdf 内置表格检测
        3. 提取结构化文本（字体、字号、位置），排除表格区域
        4. 内联图片 → buildMarkdown 组装
        """
        import fitz

        doc = fitz.open(stream=file_bytes, filetype="pdf")
        try:
            # Step 1: 提取图片
            page_images = FileParserService._extract_pdf_images(doc)

            # Step 2: 提取文本行（携带字体信息 + 表格检测）
            all_lines: List[PdfLine] = []
            for page_num in range(len(doc)):
                page = doc[page_num]

                # 2a. 使用 pymupdf 内置表格检测（比手动 X 间隙分析更准）
                table_regions = FileParserService._detect_tables_pymupdf(page)

                # 2b. 提取文本行，排除表格区域
                page_lines = FileParserService._extract_page_text_lines(
                    page, page_num, table_regions
                )
                if page_lines:
                    all_lines.extend(page_lines)
                # 页面分隔
                if page_num < len(doc) - 1:
                    all_lines.append(PdfLine.create_page_break())

            # Step 3: 内联图片
            all_lines = FileParserService._merge_images(all_lines, page_images)

            # Step 4: 构建 Markdown
            return FileParserService._build_markdown(all_lines, doc)

        finally:
            doc.close()

    # ── 图片提取 ──

    @staticmethod
    def _extract_pdf_images(doc) -> Dict[int, List[ImagePlacement]]:
        """从 PDF 提取图片，上传到 S3，返回 {page_num: [ImagePlacement]}。

        对应 Java extractAndUploadImages()。
        """
        import fitz

        page_images: Dict[int, List[ImagePlacement]] = {}
        img_counter = 1

        for page_num in range(len(doc)):
            page = doc[page_num]
            image_list = page.get_images(full=True)

            placements: List[ImagePlacement] = []

            for img_info in image_list:
                xref = img_info[0]
                try:
                    base_image = doc.extract_image(xref)
                    if not base_image:
                        continue

                    w = base_image.get("width", 0)
                    h = base_image.get("height", 0)

                    # 过滤小图标/装饰（对应 Java 50x50 阈值）
                    if w < FileParserService.MIN_IMAGE_SIZE or h < FileParserService.MIN_IMAGE_SIZE:
                        continue

                    image_bytes = base_image.get("image")
                    if not image_bytes:
                        continue

                    # 在页面上查找图片位置
                    img_rects = page.get_image_rects(img_info)
                    y_pos = img_rects[0].y1 if img_rects else float("inf")

                    # 上传到 S3
                    file_name = f"pdf_img_p{page_num + 1}_{img_counter}.png"
                    img_counter += 1
                    url = FileParserService._upload_image_to_s3(image_bytes, file_name)

                    placements.append(ImagePlacement(y=y_pos, url=url))
                    logger.debug(f"PDF 图片提取：page={page_num + 1}, size={w}x{h}, y={y_pos:.1f}")

                except Exception as e:
                    logger.warning(f"PDF 图片提取失败：page={page_num + 1}, xref={xref}, error={e}")
                    continue

            # 按 Y 坐标排序（从上到下 → y 从小到大）
            placements.sort(key=lambda p: p.y)
            page_images[page_num] = placements

        return page_images

    @staticmethod
    def _upload_image_to_s3(image_bytes: bytes, file_name: str) -> str:
        """将图片字节上传到 S3 并返回访问 URL。"""
        try:
            from apps.file.storage import S3Storage
            storage = S3Storage.get_instance()
            now = datetime.now(timezone.utc)
            object_key = f"images/pdf/{now.strftime('%Y/%m/%d')}/{file_name}"
            return storage.upload(image_bytes, object_key, content_type="image/png")
        except Exception as e:
            logger.warning(f"图片上传 S3 失败：{file_name}, error={e}")
            # 降级：返回 base64 data URI
            import base64
            return f"data:image/png;base64,{base64.b64encode(image_bytes).decode('ascii')}"

    # ── pymupdf 表格检测 ──

    @staticmethod
    def _detect_tables_pymupdf(page) -> List["TableRegion"]:
        """使用 pymupdf 内置 find_tables() 检测表格。

        返回 TableRegion 列表（含 bbox + Markdown 表格文本）。
        pymupdf 的表格检测基于线条/边框分析，比手动 X 间隙分析准确得多。
        """
        try:
            tabs = page.find_tables()
        except Exception:
            return []

        regions: List[TableRegion] = []
        for tab in tabs:
            try:
                bbox = tab.bbox  # (x0, y0, x1, y1)
                # 提取表格数据
                data = tab.extract()
                if not data or len(data) < 2:
                    continue

                # 转换为 Markdown 表格
                markdown = FileParserService._pymupdf_table_to_markdown(data)
                regions.append(TableRegion(
                    x0=bbox[0], y0=bbox[1], x1=bbox[2], y1=bbox[3],
                    markdown=markdown,
                ))
                logger.debug(f"pymupdf 检测到表格: bbox={bbox}")
            except Exception as e:
                logger.debug(f"pymupdf 表格处理失败: {e}")
                continue

        return regions

    @staticmethod
    def _pymupdf_table_to_markdown(data: List[List[Optional[str]]]) -> str:
        """将 pymupdf 表格数据转换为 Markdown 表格字符串。"""
        rows = []
        for r_idx, row in enumerate(data):
            cells = [
                (str(c).replace("\n", " ").strip() if c is not None else " ")
                for c in row
            ]
            rows.append("| " + " | ".join(cells) + " |")
            if r_idx == 0:
                rows.append("| " + " | ".join("---" for _ in cells) + " |")
        return "\n".join(rows)

    # ── 文本行提取 ──

    @staticmethod
    def _extract_page_text_lines(
        page, page_num: int, table_regions: List["TableRegion"] = None
    ) -> List[PdfLine]:
        """提取单页文本行（含字体元数据），排除表格区域。

        使用 pymupdf get_text("dict") 获取结构化文本块。
        按位置排序块 → 块间插入段落分隔 → 行内合并 span → 同行距行合并为段落。
        """
        if table_regions is None:
            table_regions = []

        raw_lines: List[PdfLine] = []
        page_height = page.rect.height
        text_dict = page.get_text("dict")
        blocks = text_dict.get("blocks", [])

        # ── 按 Y/X 坐标排序块 ──
        text_blocks = [b for b in blocks if b.get("type") == 0]
        text_blocks.sort(key=lambda b: (
            round(b.get("bbox", [0, 0, 0, 0])[1]),
            b.get("bbox", [0, 0, 0, 0])[0],
        ))

        def _is_in_table(bbox) -> bool:
            bx0, by0, bx1, by1 = bbox
            b_area = (bx1 - bx0) * (by1 - by0)
            if b_area <= 0:
                return False
            for tr in table_regions:
                ox0 = max(bx0, tr.x0)
                oy0 = max(by0, tr.y0)
                ox1 = min(bx1, tr.x1)
                oy1 = min(by1, tr.y1)
                if ox0 < ox1 and oy0 < oy1:
                    overlap = (ox1 - ox0) * (oy1 - oy0)
                    if overlap / b_area > 0.5:
                        return True
            return False

        prev_block_bottom = None

        for block in text_blocks:
            block_bbox = block.get("bbox", [0, 0, 0, 0])

            # 跳过表格区域内的块
            if _is_in_table(block_bbox):
                for tr in table_regions:
                    if abs(block_bbox[1] - tr.y0) < 15:
                        raw_lines.append(PdfLine(
                            text=tr.markdown,
                            font_size=10,
                            y=tr.y0,
                            is_table_markdown=True,
                        ))
                continue

            # 块间分隔
            if prev_block_bottom is not None:
                gap = block_bbox[1] - prev_block_bottom
                if gap > 15:
                    raw_lines.append(PdfLine(text="", y=prev_block_bottom + 1))

            block_lines = block.get("lines", [])
            if not block_lines:
                continue

            block_lines.sort(key=lambda l: l.get("bbox", [0, 0, 0, 0])[1])
            prev_block_bottom = block_bbox[3]

            for line_info in block_lines:
                spans = line_info.get("spans", [])
                if not spans:
                    continue

                y = line_info.get("bbox", [0, 0, 0, 0])[1]

                # ── 按 X 坐标排序 span，大水平间隙（>30pt）拆分为独立行 ──
                # 例如 "优势：    短板：    直觉：" 同一行但间距很大 → 拆成三行
                SPAN_H_GAP_THRESHOLD = 30
                spans_sorted = sorted(
                    [s for s in spans if s.get("text", "").strip()],
                    key=lambda s: s.get("bbox", [0, 0, 0, 0])[0],
                )
                if not spans_sorted:
                    continue

                span_groups: List[List[dict]] = []
                current_group: List[dict] = []
                prev_x1: Optional[float] = None

                for span in spans_sorted:
                    s_bbox = span.get("bbox", [0, 0, 0, 0])
                    x0 = s_bbox[0]
                    if prev_x1 is not None and x0 - prev_x1 > SPAN_H_GAP_THRESHOLD:
                        if current_group:
                            span_groups.append(current_group)
                        current_group = [span]
                    else:
                        current_group.append(span)
                    prev_x1 = s_bbox[2]

                if current_group:
                    span_groups.append(current_group)

                # ── 生成文本：多组用 \n\n 连接（确保 Markdown 段落分隔）──
                group_texts: List[str] = []
                max_font_size = 0
                is_bold = False
                is_mono = False

                for group in span_groups:
                    line_text_parts: List[str] = []
                    prev_span_x1: Optional[float] = None

                    for span in group:
                        text = span.get("text", "")
                        font_size = span.get("size", 0)
                        if font_size > max_font_size:
                            max_font_size = font_size

                        font_name = span.get("font", "")
                        font_lower = font_name.lower()

                        if any(kw in font_lower for kw in ("bold", "semibold", "heavy", "black")):
                            is_bold = True
                        if FileParserService._is_monospace_font(font_lower):
                            is_mono = True

                        s_bbox = span.get("bbox", [0, 0, 0, 0])
                        if prev_span_x1 is not None and s_bbox[0] - prev_span_x1 > 3:
                            line_text_parts.append(" ")
                        line_text_parts.append(text)
                        prev_span_x1 = s_bbox[2]

                    text = "".join(line_text_parts).strip()
                    if text and text.replace(" ", ""):
                        group_texts.append(text)

                if not group_texts:
                    continue

                combined_text = "\n\n".join(group_texts)
                pdf_line = PdfLine(
                    text=combined_text,
                    font_size=round(max_font_size, 1),
                    is_bold=is_bold,
                    is_mono=is_mono,
                    y=round(y, 1),
                )
                # 只在单组时做表格列检测
                if len(span_groups) == 1:
                    FileParserService._detect_table_columns_from_spans(
                        pdf_line, span_groups[0]
                    )
                raw_lines.append(pdf_line)

        # ── 页面末尾表格 ──
        for tr in table_regions:
            if not any(l.is_table_markdown and abs(l.y - tr.y0) < 20 for l in raw_lines):
                raw_lines.append(PdfLine(
                    text=tr.markdown, font_size=10, y=tr.y0, is_table_markdown=True
                ))

        # ── 内联多项目拆分：如 "优势：  短板：  直觉：" → 三行 ──
        raw_lines = FileParserService._split_inline_items(raw_lines)

        # ── 段落合并 ──
        merged_lines = FileParserService._merge_paragraph_lines(raw_lines)

        return merged_lines

    # ── 内联项目拆分 ──

    @staticmethod
    def _split_inline_items(lines: List[PdfLine]) -> List[PdfLine]:
        """拆分同一行中包含多个短项目符号的文本。

        例如 "优势：  短板：  直觉：" → 三个独立 PdfLine。
        如果项目是独立的 span 且水平间隙 > 30pt，已在提取阶段拆分；
        此方法处理同一个 span 或紧密 span 中未被拆分的情况。
        """
        result: List[PdfLine] = []
        for line in lines:
            if line.is_table_markdown or line.is_image:
                result.append(line)
                continue

            text = line.text
            # 按 2+ 空白字符分割
            items = re.split(r'\s{2,}', text)
            if len(items) <= 1:
                result.append(line)
                continue

            # 所有项目都应该是短文本（<30 字符）且以 ：或 : 结尾
            all_short = all(
                len(item.strip()) < 30 and re.search(r'[：:]\s*$', item.strip())
                for item in items if item.strip()
            )
            if not all_short:
                result.append(line)
                continue

            # 用双换行连接，确保 Markdown 渲染为独立段落
            combined = "\n\n".join(i.strip() for i in items if i.strip())
            result.append(PdfLine(
                text=combined, font_size=line.font_size,
                is_bold=line.is_bold, is_mono=line.is_mono,
                y=line.y,
            ))

        return result

    # ── 段落合并 ──

    @staticmethod
    def _merge_paragraph_lines(lines: List[PdfLine]) -> List[PdfLine]:
        """将同一段落内的行合并（Y 间距 ≤ 1.4× 估算行高），恢复完整句子。

        PDF 文本提取的一个常见问题是每行作为独立字符串返回。
        此方法通过分析 Y 间距和行尾字符来重建段落。
        """
        if not lines:
            return lines

        # 估算页面平均行高
        gaps = []
        for i in range(1, len(lines)):
            if (not lines[i-1].text.strip() or not lines[i].text.strip()
                    or lines[i-1].is_image or lines[i].is_image
                    or lines[i-1].is_table_markdown or lines[i].is_table_markdown):
                continue
            g = lines[i].y - lines[i-1].y
            if 2 < g < 30:
                gaps.append(g)

        if not gaps:
            return lines

        avg_line_height = sum(gaps) / len(gaps)
        merge_threshold = avg_line_height * 1.4  # 合并阈值

        merged: List[PdfLine] = []
        buffer_lines: List[PdfLine] = []

        def _flush_buffer():
            if not buffer_lines:
                return
            if len(buffer_lines) == 1:
                merged.append(buffer_lines[0])
            else:
                # 检测是否所有行都是短 "项目符号" 行（如 "优势：" "短板：" "直觉："）
                # 这些是并列项，不应该合并，每项保持独立行
                all_short_items = all(
                    len(l.text) < 40 and re.search(r'[：:]\s*$', l.text)
                    for l in buffer_lines
                )
                if all_short_items:
                    # 短项目符号行 → 用双换行连接，确保 Markdown 渲染为独立段落
                    combined_text = "\n\n".join(l.text for l in buffer_lines)
                    merged.append(PdfLine(
                        text=combined_text,
                        font_size=buffer_lines[0].font_size,
                        is_bold=any(l.is_bold for l in buffer_lines),
                        is_mono=any(l.is_mono for l in buffer_lines),
                        y=buffer_lines[0].y,
                    ))
                else:
                    # 合并段落：行间加空格
                    combined_text = " ".join(l.text for l in buffer_lines)
                    max_fs = max(l.font_size for l in buffer_lines)
                    is_b = any(l.is_bold for l in buffer_lines)
                    merged.append(PdfLine(
                        text=combined_text,
                        font_size=max_fs,
                        is_bold=is_b,
                        is_mono=any(l.is_mono for l in buffer_lines),
                        y=buffer_lines[0].y,
                    ))
            buffer_lines.clear()

        for line in lines:
            # 特殊行直接 flush + 保留
            if line.is_image or line.is_table_markdown:
                _flush_buffer()
                merged.append(line)
                continue

            # 空行：段落分隔
            if not line.text.strip():
                _flush_buffer()
                merged.append(line)
                continue

            # ── 段落标题检测：短行 + 以中文/英文冒号结尾 ──
            is_header = (
                len(line.text) < 40
                and re.search(r'[：:]\s*$', line.text)
            )
            if is_header or line.is_bold:
                _flush_buffer()
                merged.append(line)
                continue

            # 第一个非空行
            if not buffer_lines:
                buffer_lines.append(line)
                continue

            last = buffer_lines[-1]
            gap = line.y - last.y if last.y is not None and line.y is not None else 999

            # 新行字号明显更大 → 新段落
            if last.font_size > 0 and line.font_size > last.font_size * 1.12:
                _flush_buffer()
                buffer_lines.append(line)
                continue

            # 行距过大 → 新段落
            if gap > merge_threshold:
                _flush_buffer()
                buffer_lines.append(line)
                continue

            # 同一段落：加入 buffer
            buffer_lines.append(line)

        _flush_buffer()
        return merged

    @staticmethod
    def _detect_table_columns_from_spans(pdf_line: PdfLine, spans: List[dict]) -> None:
        """按 X 坐标间隙检测表格列（>12pt 间隙 = 列分隔）。

        对应 Java detectTableColumns()。
        """
        if len(spans) < 3:
            return

        # 为每个 span 添加扁平 x0 字段
        processed_spans = []
        for s in spans:
            bbox = s.get("bbox", [0, 0, 0, 0])
            s_copy = dict(s)
            s_copy["x0"] = bbox[0]
            s_copy["x1"] = bbox[2]
            processed_spans.append(s_copy)

        # 按 X 坐标排序
        sorted_spans = sorted(processed_spans, key=lambda s: s["x0"])

        # 检测列间隙
        gaps_before: List[int] = []
        prev_end_x = -float("inf")
        for i, span in enumerate(sorted_spans):
            x0 = span["x0"]
            x1 = span["x1"]
            if i > 0 and prev_end_x > 0 and x0 - prev_end_x > FileParserService.TABLE_COLUMN_GAP:
                gaps_before.append(i)
            prev_end_x = max(prev_end_x, x1)

        if not gaps_before:
            return

        # 按间隙拆分列
        cols: List[str] = []
        col_x: List[float] = []

        start = 0
        for gi in gaps_before + [len(sorted_spans)]:
            col_text = "".join(
                s.get("text", "") for s in sorted_spans[start:gi]
            ).strip()
            col_x.append(sorted_spans[start]["x0"])
            cols.append(col_text)
            start = gi

        pdf_line.columns = cols
        pdf_line.column_x = col_x
        pdf_line._raw_spans = processed_spans  # 保存原始 span 用于列模板重分配

    # ── 图片内联 ──

    @staticmethod
    def _merge_images(
        lines: List[PdfLine], page_images: Dict[int, List[ImagePlacement]]
    ) -> List[PdfLine]:
        """按 Y 坐标将图片插入文本行之间。

        对应 Java mergeImagesByPosition()。
        """
        # 按页面分组行
        page_lines: Dict[int, List[PdfLine]] = {}
        current_page = 0
        for line in lines:
            if line.is_page_break:
                current_page += 1
                continue
            page_lines.setdefault(current_page, []).append(line)

        result: List[PdfLine] = []

        for page_num in sorted(set(list(page_lines.keys()) + list(page_images.keys()))):
            plines = page_lines.get(page_num, [])
            pimages = page_images.get(page_num, [])

            merged: List[PdfLine] = []
            img_idx = 0

            for line in plines:
                ly = line.y if line.y is not None else float("inf")
                # 在该行之前插入所有 Y ≤ 该行 Y 的图片
                while img_idx < len(pimages) and pimages[img_idx].y <= ly:
                    merged.append(PdfLine.create_image(pimages[img_idx].url))
                    img_idx += 1
                merged.append(line)

            # 剩余图片放在该页末尾
            while img_idx < len(pimages):
                merged.append(PdfLine.create_image(pimages[img_idx].url))
                img_idx += 1

            if result:
                result.append(PdfLine.create_page_break())
            result.extend(merged)

        return result

    # ══════════════════════════════════════════════════════════════════════
    # Markdown 构建
    # ══════════════════════════════════════════════════════════════════════

    @staticmethod
    def _build_markdown(lines: List[PdfLine], doc=None) -> str:
        """从 PdfLine 列表构建 Markdown 字符串。

        匹配 Java buildMarkdown() 流程：
        1. 列表规范化（• → -）
        2. 计算基准字号
        3. 代码行检测
        4. 代码段间隙填充
        5. 表格分组检测
        6. Markdown 组装
        """
        # 1. 列表规范化
        lines = FileParserService._normalize_bullet_lists(lines)

        # 2. 计算基准字号（25 百分位）
        base_font_size = FileParserService._compute_base_font_size(lines)

        # 3-4. 代码行检测 + 间隙填充
        in_code_block = FileParserService._detect_code_blocks(lines)
        heading_levels = []
        for line in lines:
            if line.is_image or line.is_page_break or not line.text.strip():
                heading_levels.append(0)
            else:
                heading_levels.append(
                    FileParserService._compute_heading_level(
                        line.font_size, base_font_size, line.is_bold
                    )
                )

        # 5. 表格分组
        table_groups = FileParserService._detect_table_groups(lines)

        # 6. Markdown 组装
        return FileParserService._assemble_markdown(
            lines, in_code_block, heading_levels, table_groups
        )

    @staticmethod
    def _normalize_bullet_lists(lines: List[PdfLine]) -> List[PdfLine]:
        """拆分 PDFBox 合并的项目符号行，将 • 改为 -。

        对应 Java normalizeBulletLists()。
        """
        result: List[PdfLine] = []
        for line in lines:
            if line.is_page_break or line.is_image:
                result.append(line)
                continue

            # 按项目符号拆分（正向前瞻）
            parts = re.split(r"(?=•)", line.text)
            if len(parts) <= 1:
                # 单个条目，仅转换项目符号
                result.append(FileParserService._convert_bullet(line))
            else:
                for part in parts:
                    part = part.strip()
                    if not part:
                        continue
                    new_line = PdfLine(
                        text=part,
                        font_size=line.font_size,
                        is_bold=line.is_bold,
                        is_mono=line.is_mono,
                        y=line.y,
                    )
                    result.append(FileParserService._convert_bullet(new_line))
        return result

    @staticmethod
    def _convert_bullet(line: PdfLine) -> PdfLine:
        """将 • 项目符号转换为 Markdown 的 - 。"""
        if line.text.startswith("•"):
            line.text = "- " + line.text[1:].lstrip()
        return line

    @staticmethod
    def _compute_base_font_size(lines: List[PdfLine]) -> float:
        """计算基准字号（25 百分位）。

        对应 Java computeBaseFontSize()。
        """
        sizes = sorted(
            l.font_size
            for l in lines
            if l.text.strip() and not l.is_image and not l.is_page_break and l.font_size > 0
        )
        if not sizes:
            return 12.0
        p25_index = max(0, len(sizes) // 4)
        return sizes[p25_index]

    @staticmethod
    def _compute_heading_level(font_size: float, base_font_size: float, is_bold: bool) -> int:
        """按字号/基准比率计算标题级别 1-6。

        对应 Java computeHeadingLevel()。
        """
        if base_font_size <= 0:
            return 0
        ratio = font_size / base_font_size
        if ratio >= 2.0:
            return 1
        if ratio >= 1.6:
            return 2
        if ratio >= 1.35:
            return 3
        if ratio >= 1.2:
            return 4 if is_bold else 0
        if ratio >= 1.1 and is_bold:
            return 5
        if ratio >= 0.95 and is_bold and font_size >= 10:
            return 6
        return 0

    # ── 代码块检测 ──

    @staticmethod
    def _detect_code_blocks(lines: List[PdfLine]) -> List[bool]:
        """检测代码块行（等宽字体 + 内容启发式）。

        匹配 Java 代码块检测流程。
        """
        n = len(lines)
        is_code = [False] * n

        # 第一遍：标记候选代码行
        for i, line in enumerate(lines):
            if line.is_image or line.is_page_break:
                continue
            if not line.text.strip():
                continue
            if line.is_mono or FileParserService._looks_like_code_line(line.text):
                is_code[i] = True

        # 第二遍：填充代码段间隙
        FileParserService._fill_code_segment_gaps(lines, is_code)

        # 第三遍：标记 ≥2 连续行为代码块
        in_code_block = [False] * n
        i = 0
        while i < n:
            if is_code[i] and lines[i].text.strip():
                start = i
                while i < n and is_code[i]:
                    i += 1
                length = i - start
                if length >= FileParserService.CODE_BLOCK_MIN_LINES:
                    for j in range(start, i):
                        in_code_block[j] = True
                elif length == 1 and FileParserService._is_strong_isolated_code_line(
                    lines[start].text
                ):
                    in_code_block[start] = True
            else:
                i += 1

        return in_code_block

    @staticmethod
    def _fill_code_segment_gaps(lines: List[PdfLine], is_code: List[bool]) -> None:
        """填充代码段之间的短间隙。

        对应 Java fillCodeSegmentGaps()。
        """
        n = len(is_code)
        i = 0
        while i < n:
            if not is_code[i] or not lines[i].text.strip():
                i += 1
                continue

            # 找代码段结尾
            seg_end = i
            while seg_end + 1 < n and is_code[seg_end + 1] and lines[seg_end + 1].text.strip():
                seg_end += 1

            # 跳过空行找到间隙起点
            gap_start = seg_end + 1
            while gap_start < n and not lines[gap_start].text.strip():
                gap_start += 1
            if gap_start >= n:
                break

            # 找下一个代码段起点
            next_start = gap_start
            while next_start < n and not is_code[next_start]:
                next_start += 1
            if next_start >= n:
                break

            gap_len = next_start - gap_start
            is_cont = FileParserService._is_code_continuation(lines, seg_end, next_start)
            all_trivial = FileParserService._all_trivial_gap_lines(lines, gap_start, next_start)

            if is_cont and gap_len <= 20 and all_trivial:
                for j in range(seg_end + 1, next_start):
                    is_code[j] = True
                i = next_start - 1
            elif not is_cont and gap_len <= 2 and all_trivial:
                for j in range(seg_end + 1, next_start):
                    is_code[j] = True
                i = next_start - 1
            else:
                i = seg_end

            i += 1

    @staticmethod
    def _is_code_continuation(lines: List[PdfLine], before_idx: int, after_idx: int) -> bool:
        """检查两段代码是否为连续（方法链等）。"""
        before = lines[before_idx].text.strip()
        after = lines[after_idx].text.strip()
        return (
            before.endswith(".")
            or before.endswith("(")
            or before.endswith(",")
            or after.startswith(".")
            or after.startswith(")")
        )

    @staticmethod
    def _all_trivial_gap_lines(lines: List[PdfLine], from_idx: int, to_idx: int) -> bool:
        """检查间隙行是否都是无害的（非正文内容）。"""
        for j in range(from_idx, to_idx):
            t = lines[j].text.strip()
            if not t:
                continue
            if t.startswith("__PAGE_BREAK__"):
                return False
            if re.search(r"[\u4e00-\u9fff]", t):
                return False
            if re.search(r"[。！？；：、，…]", t):
                return False
            if len(t) > 80:
                return False
            if len(t.split()) > 8:
                return False
        return True

    @staticmethod
    def _is_strong_isolated_code_line(text: str) -> bool:
        """检查单行是否为强代码信号（如类声明、函数签名）。"""
        t = text.strip()
        return bool(
            re.match(r"^(public|private|protected|class|interface|def|async|function)\s", t)
            or re.match(r"^@\w+", t)
            or t.endswith("{")
        )

    @staticmethod
    def _looks_like_code_line(text: str) -> bool:
        """内容启发式代码行检测。

        对应 Java looksLikeCodeLine()。
        """
        t = text.strip()

        # 独立花括号
        if t in ("{", "}"):
            return True

        if len(t) < 3:
            return False

        # 关键字开头（Java / Python）
        if t.startswith(FileParserService.CODE_KEYWORDS_START):
            return True

        # 注解
        if re.match(r"^@\w+", t):
            return True

        # 行末 { } ;
        if t.endswith("{") or t.endswith("}") or t.endswith(";"):
            return True

        # 方法链式调用
        if t.startswith(".") and len(t) > 2:
            return True

        # 缩进行（≥2 空格）+ 括号/等号/关键字
        if re.match(r"^\s{2,}", t) and (
            "(" in t or "=" in t or re.search(
                r"\b(new|if|for|while|try|catch|throw|throws|extends|implements|def|elif|else)\b", t
            )
        ):
            return True

        # XML/HTML 标签
        if t.startswith("<") and ">" in t:
            return True
        if t.startswith("</"):
            return True
        if t.startswith("<?xml"):
            return True

        # SQL 关键字
        if re.match(rf"^\s*({'|'.join(FileParserService.SQL_KEYWORDS)})\b", t):
            return True

        # 注释
        if t.startswith("//") or t.startswith("/*") or t.startswith("* ") or t.startswith("#"):
            return True
        if t.startswith("<!--"):
            return True

        # 字符串字面量
        if t.startswith('"') and (t.endswith('"') or t.endswith('",')):
            return True

        # 静态引用
        if re.match(r"^\w+\.\w+,?$", t) and len(t) > 5:
            return True

        # CLI 长选项
        if re.search(r"\s--\w+", t):
            return True

        # 配置赋值（引号+等号+无中文）
        if '"' in t and "=" in t and "：" not in t and not re.search(r"[\u4e00-\u9fff]", t):
            return True

        return False

    @staticmethod
    def _is_monospace_font(font_name: str) -> bool:
        """检查字体名是否为等宽字体。

        对应 Java isMonospacePdfFont()。
        """
        mono_keywords = (
            "courier", "consolas", "monaco", "menlo", "monospace",
            "source code", "fira code", "fira mono", "jetbrains",
            "dejavu sans mono", "lucida console", "droid sans mono",
        )
        return any(kw in font_name for kw in mono_keywords)

    @staticmethod
    def _guess_code_language(lines: List[PdfLine], from_idx: int, end_idx: int) -> str:
        """推断代码块语言。

        对应 Java guessCodeLanguage()。
        """
        java_score, sql_score, xml_score, py_score = 0, 0, 0, 0
        check_count = min(end_idx - from_idx, 8)

        for i in range(from_idx, from_idx + check_count):
            t = lines[i].text.strip()

            if re.search(
                r"\b(public|private|protected|class|void|import|package|super|this|return|static"
                r"|final|new|try|catch|throw|throws|extends|implements)\b", t
            ):
                java_score += 1
            if t.endswith(";"):
                java_score += 1

            if re.match(
                rf"^\s*({'|'.join(FileParserService.SQL_KEYWORDS)})\b", t
            ):
                sql_score += 2
            if re.search(
                r"\b(ALTER TABLE|CREATE TABLE|DROP TABLE|ADD INDEX|ADD COLUMN|CREATE INDEX)\b", t
            ):
                sql_score += 3

            if t.startswith("<?xml"):
                xml_score += 3
            elif t.startswith("</"):
                xml_score += 2
            elif t.startswith("<") and t.endswith(">") and len(t) > 5:
                xml_score += 1

            if re.search(r"\b(def|class|import|from|elif|raise|yield|lambda)\b", t):
                py_score += 1
            if re.search(r"\b(print|range|enumerate|zip|len|str|int|dict|list|set|tuple)", t):
                py_score += 1

        if xml_score > max(java_score, sql_score, py_score) and xml_score >= 2:
            return "xml"
        if sql_score > max(java_score, xml_score, py_score) and sql_score >= 2:
            return "sql"
        if py_score > max(java_score, sql_score, xml_score) and py_score >= 2:
            return "python"
        if java_score > 0:
            return "java"
        return "text"

    # ── 表格分组检测 ──

    @staticmethod
    def _detect_table_groups(lines: List[PdfLine]) -> Dict[int, str]:
        """检测连续表格行并格式化为 Markdown 表格。

        匹配 Java detectTableGroups()。
        """
        result: Dict[int, str] = {}
        i = 0
        while i < len(lines):
            line = lines[i]
            if not line.columns or len(line.columns) < 2:
                i += 1
                continue

            # 找连续表格行的结尾
            start = i
            end = i + 1
            template_col_x = line.column_x

            while end < len(lines):
                next_line = lines[end]

                # 尝试直接列匹配
                if (next_line.columns
                        and len(next_line.columns) == len(line.columns)
                        and FileParserService._columns_aligned(line.columns, line.column_x,
                                                                next_line.columns, next_line.column_x)):
                    end += 1
                    continue

                # 尝试 X 坐标重新分配（处理空单元格/逗号误判）
                if (next_line._raw_spans and template_col_x
                        and len(template_col_x) >= 2):
                    FileParserService._apply_column_template(next_line, template_col_x)
                    if (next_line.columns
                            and len(next_line.columns) == len(line.columns)
                            and FileParserService._columns_aligned(line.columns, line.column_x,
                                                                    next_line.columns, next_line.column_x)):
                        end += 1
                        continue

                break

            row_count = end - start
            if row_count < 2:  # 单行不算表格
                i = end
                continue

            # 构建 Markdown 表格
            table_lines = []
            for r in range(start, end):
                row = lines[r]
                cells = "| " + " | ".join(c if c else " " for c in row.columns) + " |"
                table_lines.append(cells)
                if r == start:
                    table_lines.append(
                        "| " + " | ".join("---" for _ in row.columns) + " |"
                    )

            result[start] = "\n".join(table_lines)
            i = end

        return result

    @staticmethod
    def _columns_aligned(
        cols_a: List[str], x_a: List[float],
        cols_b: List[str], x_b: List[float],
    ) -> bool:
        """检查两行列 X 坐标是否对齐（误差 ≤5pt）。"""
        if len(cols_a) != len(cols_b) or len(x_a) != len(x_b):
            return False
        for x1, x2 in zip(x_a, x_b):
            if abs(x1 - x2) > 5:
                return False
        return True

    @staticmethod
    def _apply_column_template(line: PdfLine, template_x: List[float]) -> None:
        """按第一行列模板重新分配原始 span 文本。"""
        if not line._raw_spans or not template_x:
            return

        col_count = len(template_x)
        # 计算列中点（用于 span 归属）
        midpoints = []
        for c in range(col_count):
            if c < col_count - 1:
                midpoints.append((template_x[c] + template_x[c + 1]) / 2)
            else:
                midpoints.append(float("inf"))

        cols = [""] * col_count
        for span in line._raw_spans:
            sx = span.get("x0", 0)
            # 找最近的列
            col_idx = 0
            for mp_idx, mp in enumerate(midpoints):
                if sx < mp:
                    col_idx = mp_idx
                    break
            if col_idx < col_count:
                cols[col_idx] += span.get("text", "")

        line.columns = [c.strip() for c in cols]
        line.column_x = list(template_x)

    # ── Markdown 组装 ──

    @staticmethod
    def _assemble_markdown(
        lines: List[PdfLine],
        in_code_block: List[bool],
        heading_levels: List[int],
        table_groups: Dict[int, str],
    ) -> str:
        """组装最终 Markdown 字符串。

        匹配 Java buildMarkdown() 主循环。
        """
        sb: List[str] = []
        i = 0
        n = len(lines)
        code_open = False
        prev_was_bullet = False

        while i < n:
            line = lines[i]

            # 页面分隔 → 空行
            if line.is_page_break:
                if code_open:
                    sb.append("```\n")
                    code_open = False
                i += 1
                continue

            # 图片行
            if line.is_image:
                if code_open:
                    sb.append("```\n")
                    code_open = False
                sb.append(f"\n{line.text}\n")
                prev_was_bullet = False
                i += 1
                continue

            # pymupdf 表格 Markdown 行（已含完整表格字符串）
            if line.is_table_markdown:
                if code_open:
                    sb.append("```\n")
                    code_open = False
                sb.append(f"\n{line.text}\n\n")
                prev_was_bullet = False
                i += 1
                continue

            # 表格块
            if i in table_groups:
                if code_open:
                    sb.append("```\n")
                    code_open = False
                sb.append("\n")
                sb.append(table_groups[i])
                sb.append("\n")
                # 跳过表格覆盖的所有行
                table_text = table_groups[i]
                i += table_text.count("\n") + 1
                prev_was_bullet = False
                continue

            # 空行
            if not line.text.strip():
                if code_open:
                    sb.append("\n")  # 保持代码块内空行
                else:
                    sb.append("\n")
                    prev_was_bullet = False
                i += 1
                continue

            # 代码块
            if in_code_block[i]:
                # 跳过大括号语言标签
                if line.text.strip() in ("{", "}", "java", "python", "sql", "xml", "text"):
                    i += 1
                    continue

                if not code_open:
                    lang = FileParserService._guess_code_language(
                        lines, i,
                        next((j for j in range(i + 1, n) if not in_code_block[j]), n)
                    )
                    sb.append(f"\n```{lang}\n")
                    code_open = True
                sb.append(line.text + "\n")
                i += 1
                continue
            else:
                if code_open:
                    sb.append("```\n")
                    code_open = False

            # 标题行
            h_level = heading_levels[i] if i < len(heading_levels) else 0
            if h_level > 0:
                # 级别 6 标题：限制 ≤20 字符（匹配 Java 行为）
                if h_level == 6 and len(line.text) > 20:
                    h_level = 0

            if h_level > 0:
                sb.append(f"\n{'#' * h_level} {line.text}\n")
                prev_was_bullet = False
                i += 1
                continue

            # 粗体行（非标题）
            if line.is_bold and line.text.strip():
                sb.append(f"\n**{line.text}**\n")
                prev_was_bullet = False
                i += 1
                continue

            # 正文行（每个 PdfLine 是一个完整段落，双换行分隔）
            text = line.text
            is_bullet = text.startswith("- ")

            if is_bullet:
                if prev_was_bullet:
                    sb.append(f"{text}\n")
                else:
                    sb.append(f"\n{text}\n")
                prev_was_bullet = True
            else:
                if prev_was_bullet:
                    sb.append("\n")  # 列表后加空行
                sb.append(f"{text}\n\n")
                prev_was_bullet = False

            i += 1

        # 关闭未闭合的代码块
        if code_open:
            sb.append("```\n")

        return FileParserService._clean_markdown("".join(sb))

    @staticmethod
    def _clean_markdown(text: str) -> str:
        """清理多余空行（4+ → 3）。

        对应 Java cleanMarkdown()。
        """
        if not text:
            return ""
        return re.sub(r"\n{4,}", "\n\n\n", text).strip()

    # ══════════════════════════════════════════════════════════════════════
    # DOCX 解析
    # ══════════════════════════════════════════════════════════════════════

    @staticmethod
    def _parse_docx(file_bytes: bytes) -> str:
        """将 DOCX 文件解析为 Markdown。

        使用 python-docx 提取段落、表格和内联格式。
        """
        from docx import Document
        from docx.opc.constants import RELATIONSHIP_TYPE as RT

        doc = Document(io.BytesIO(file_bytes))
        sb: List[str] = []

        # 图片提取
        image_map: Dict[str, str] = {}
        try:
            for rel in doc.part.rels.values():
                if rel.reltype == RT.IMAGE:
                    img_bytes = rel.target_part.blob
                    ext = os.path.splitext(rel.target_part.partname)[1] or ".png"
                    url = FileParserService._upload_image_to_s3(
                        img_bytes, f"docx_img_{uuid.uuid4().hex[:8]}{ext}"
                    )
                    image_map[rel.rId] = url
        except Exception as e:
            logger.warning(f"DOCX 图片提取失败: {e}")

        # 遍历 body 元素（段落 + 表格）
        for child in doc.element.body:
            tag = child.tag.split("}")[-1] if "}" in child.tag else child.tag

            if tag == "p":
                para = None
                for p in doc.paragraphs:
                    if p._element is child:
                        para = p
                        break

                if para is None:
                    continue

                text = FileParserService._parse_docx_paragraph(para, image_map)
                if text.strip():
                    sb.append(text)

            elif tag == "tbl":
                table = None
                for t in doc.tables:
                    if t._element is child:
                        table = t
                        break
                if table is not None:
                    markdown_table = FileParserService._parse_docx_table(table, image_map)
                    if markdown_table:
                        sb.append(markdown_table)

        return "\n\n".join(sb)

    @staticmethod
    def _parse_docx_paragraph(para, image_map: Dict[str, str]) -> str:
        """解析 DOCX 段落到 Markdown。"""
        style_name = para.style.name if para.style else ""

        # 检查内联图片
        for run in para.runs:
            for drawing in run._element.findall(".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}blip"):
                embed = drawing.get(
                    "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed"
                )
                if embed and embed in image_map:
                    return f"![]({image_map[embed]})"

        # 构建文本（含内联格式）
        text_parts = []
        for run in para.runs:
            t = run.text
            if not t:
                continue
            if run.bold:
                t = f"**{t}**"
            if run.italic:
                t = f"*{t}*"
            text_parts.append(t)

        full_text = "".join(text_parts).strip()
        if not full_text:
            return ""

        # 标题映射
        if "Heading 1" in style_name:
            return f"# {full_text}"
        elif "Heading 2" in style_name:
            return f"## {full_text}"
        elif "Heading 3" in style_name:
            return f"### {full_text}"
        elif "Heading" in style_name:
            return f"#### {full_text}"

        # 列表检测
        if para.style and para.style.name and "List" in para.style.name:
            return f"- {full_text}"

        return full_text

    @staticmethod
    def _parse_docx_table(table, image_map: Dict[str, str]) -> str:
        """解析 DOCX 表格到 Markdown 表格。"""
        rows = table.rows
        if not rows:
            return ""

        result = []
        for r_idx, row in enumerate(rows):
            cells = []
            for cell in row.cells:
                cell_text = cell.text.replace("\n", " ").strip()
                cells.append(cell_text if cell_text else " ")
            result.append("| " + " | ".join(cells) + " |")
            if r_idx == 0:
                result.append("| " + " | ".join("---" for _ in cells) + " |")

        return "\n".join(result)

    # ══════════════════════════════════════════════════════════════════════
    # XLSX 解析
    # ══════════════════════════════════════════════════════════════════════

    @staticmethod
    def _parse_xlsx(file_bytes: bytes) -> str:
        """将 XLSX 文件解析为 Markdown 表格。

        使用 openpyxl，每个工作表转换为一个 Markdown 表格。
        """
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
        sb: List[str] = []

        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            rows = list(ws.iter_rows(values_only=True))

            if not rows:
                continue

            # 截断空行
            while rows and all(c is None for c in rows[-1]):
                rows.pop()
            if not rows:
                continue

            sb.append(f"## {sheet_name}\n")

            max_cols = max(len(row) for row in rows)

            for r_idx, row in enumerate(rows):
                cells = [
                    str(cell).replace("\n", " ") if cell is not None else " "
                    for cell in row
                ]
                # 补齐列
                while len(cells) < max_cols:
                    cells.append(" ")
                sb.append("| " + " | ".join(cells) + " |")
                if r_idx == 0:
                    sb.append("| " + " | ".join("---" for _ in cells) + " |")

            sb.append("")

        wb.close()
        return "\n".join(sb)

    # ══════════════════════════════════════════════════════════════════════
    # PPTX 解析（内置 zipfile + XML，无需 python-pptx）
    # ══════════════════════════════════════════════════════════════════════

    # OOXML 命名空间
    _A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    _P_NS = "{http://schemas.openxmlformats.org/presentationml/2006/main}"

    @staticmethod
    def parse_pptx_slides(file_bytes: bytes) -> List[Dict[str, Any]]:
        """解析 PPTX，返回逐页结构化数据（供幻灯片预览使用）。

        PPTX 本质是 zip + XML，这里直接解析，不依赖 python-pptx。

        Returns:
            List[dict]: 每页包含 index(1-based) / title / texts / notes / imageCount
        """
        import zipfile

        a_ns = FileParserService._A_NS
        p_ns = FileParserService._P_NS

        from xml.etree import ElementTree as ET

        slides: List[Dict[str, Any]] = []
        with zipfile.ZipFile(io.BytesIO(file_bytes)) as zf:
            names = zf.namelist()

            def _slide_no(name: str) -> int:
                try:
                    return int(os.path.splitext(os.path.basename(name))[0].replace("slide", ""))
                except ValueError:
                    return 0

            slide_names = sorted(
                [n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)],
                key=_slide_no,
            )

            # notesSlide 与 slide 的对应关系记录在 slides/_rels 中
            notes_map: Dict[int, str] = {}
            rel_ns = "{http://schemas.openxmlformats.org/package/2006/relationships}"
            for n in names:
                m = re.fullmatch(r"ppt/slides/_rels/slide(\d+)\.xml\.rels", n)
                if not m:
                    continue
                try:
                    rel_root = ET.fromstring(zf.read(n))
                except ET.ParseError:
                    continue
                for rel in rel_root.iter(f"{rel_ns}Relationship"):
                    target = rel.get("Target") or ""
                    if "notesSlide" in target:
                        notes_map[int(m.group(1))] = os.path.normpath(
                            os.path.join("ppt/slides", target)
                        )

            for idx, name in enumerate(slide_names, 1):
                try:
                    root = ET.fromstring(zf.read(name))
                except ET.ParseError as e:
                    logger.warning(f"PPTX 幻灯片解析失败: {name}, error={e}")
                    slides.append(
                        {"index": idx, "title": "", "texts": [], "notes": "", "imageCount": 0}
                    )
                    continue

                title = ""
                texts: List[str] = []
                for sp in root.iter(f"{p_ns}sp"):
                    # 形状内所有文本段落
                    paragraphs: List[str] = []
                    for p in sp.iter(f"{a_ns}p"):
                        line = "".join(
                            (t.text or "") for t in p.iter(f"{a_ns}t")
                        ).strip()
                        if line:
                            paragraphs.append(line)
                    if not paragraphs:
                        continue

                    ph = sp.find(f".//{p_ns}ph")
                    ph_type = (ph.get("type") or "") if ph is not None else ""
                    if not title and ("title" in ph_type or "ctrTitle" in ph_type):
                        title = paragraphs[0]
                        texts.extend(paragraphs[1:])
                    else:
                        texts.extend(paragraphs)

                image_count = sum(1 for _ in root.iter(f"{p_ns}pic"))

                # 备注
                notes = ""
                notes_name = notes_map.get(idx)
                if notes_name and notes_name in names:
                    try:
                        notes_root = ET.fromstring(zf.read(notes_name))
                        notes = "\n".join(
                            (t.text or "").strip()
                            for t in notes_root.iter(f"{a_ns}t")
                            if (t.text or "").strip()
                        )
                    except Exception:
                        notes = ""

                slides.append(
                    {
                        "index": idx,
                        "title": title,
                        "texts": texts,
                        "notes": notes,
                        "imageCount": image_count,
                    }
                )

        if not slides:
            logger.warning("PPTX 中没有解析到任何幻灯片")
        return slides

    @staticmethod
    def _parse_pptx(file_bytes: bytes) -> str:
        """将 PPTX 解析为 Markdown（每页一个章节）。"""
        slides = FileParserService.parse_pptx_slides(file_bytes)
        sb: List[str] = []
        for slide in slides:
            heading = slide.get("title") or f"幻灯片 {slide['index']}"
            sb.append(f"## {heading}")
            for text in slide.get("texts", []):
                sb.append(text)
            if slide.get("imageCount"):
                sb.append(f"> （本页含 {slide['imageCount']} 张图片）")
            if slide.get("notes"):
                sb.append(f"<details><summary>备注</summary>\n\n{slide['notes']}\n\n</details>")
            sb.append("")
        return "\n".join(sb).strip()

    # ══════════════════════════════════════════════════════════════════════
    # 文本类格式
    # ══════════════════════════════════════════════════════════════════════

    @staticmethod
    def _decode_text(file_bytes: bytes) -> str:
        """解码文本字节（优先 UTF-8，回退 GBK / latin-1）。"""
        for encoding in ("utf-8", "utf-8-sig", "gbk", "latin-1"):
            try:
                return file_bytes.decode(encoding)
            except (UnicodeDecodeError, LookupError):
                continue
        return file_bytes.decode("utf-8", errors="replace")

    @staticmethod
    def _parse_tabular(file_bytes: bytes, ext: str) -> str:
        """将 CSV / TSV 转为 Markdown 表格。"""
        import csv

        text = FileParserService._decode_text(file_bytes)
        delimiter = "\t" if ext == "tsv" else ","
        rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
        rows = [r for r in rows if any(cell.strip() for cell in r)]
        if not rows:
            return ""

        max_cols = max(len(r) for r in rows)
        sb: List[str] = []
        for r_idx, row in enumerate(rows):
            cells = [(row[i] if i < len(row) else "").replace("\n", " ") or " " for i in range(max_cols)]
            sb.append("| " + " | ".join(c.strip() for c in cells) + " |")
            if r_idx == 0:
                sb.append("| " + " | ".join("---" for _ in range(max_cols)) + " |")
        return "\n".join(sb)

    @staticmethod
    def _wrap_code_block(text: str, ext: str) -> str:
        """将结构化数据/源码包成带语言标注的代码块。"""
        lang = {"yml": "yaml", "htm": "html"}.get(ext, ext)
        body = text if text.endswith("\n") else text + "\n"
        return f"```{lang}\n{body}```"

    @staticmethod
    def _parse_html(file_bytes: bytes) -> str:
        """将 HTML 转为 Markdown（标准库 HTMLParser，无需第三方依赖）。"""
        from html.parser import HTMLParser

        class _MarkdownConverter(HTMLParser):
            def __init__(self) -> None:
                super().__init__(convert_charrefs=True)
                self.parts: List[str] = []
                self._skip_depth = 0
                self._list_depth = 0
                self._in_table = False
                self._row: List[str] = []
                self._cell: List[str] = []

            def handle_starttag(self, tag, attrs):
                if tag in ("script", "style"):
                    self._skip_depth += 1
                elif tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
                    self.parts.append("\n" + "#" * int(tag[1]) + " ")
                elif tag in ("p", "div", "section", "article"):
                    self.parts.append("\n\n")
                elif tag == "br":
                    self.parts.append("\n")
                elif tag == "li":
                    self.parts.append("\n" + "  " * self._list_depth + "- ")
                elif tag in ("ul", "ol"):
                    self._list_depth += 1
                elif tag == "table":
                    self._in_table = True
                    self.parts.append("\n\n")
                elif tag == "tr" and self._in_table:
                    self._row = []
                elif tag in ("td", "th") and self._in_table:
                    self._cell = []
                elif tag in ("strong", "b"):
                    self.parts.append("**")
                elif tag in ("em", "i"):
                    self.parts.append("*")

            def handle_endtag(self, tag):
                if tag in ("script", "style"):
                    self._skip_depth = max(0, self._skip_depth - 1)
                elif tag in ("ul", "ol"):
                    self._list_depth = max(0, self._list_depth - 1)
                    self.parts.append("\n")
                elif tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
                    self.parts.append("\n")
                elif tag in ("td", "th") and self._in_table:
                    self._row.append(" ".join("".join(self._cell).split()) or " ")
                elif tag == "tr" and self._in_table:
                    self.parts.append("| " + " | ".join(self._row) + " |\n")
                elif tag == "table":
                    self._in_table = False
                    self.parts.append("\n")
                elif tag in ("strong", "b"):
                    self.parts.append("**")
                elif tag in ("em", "i"):
                    self.parts.append("*")

            def handle_data(self, data):
                if self._skip_depth:
                    return
                if self._in_table and self._cell is not None:
                    self._cell.append(data)
                else:
                    self.parts.append(data)

        parser = _MarkdownConverter()
        parser.feed(FileParserService._decode_text(file_bytes))
        text = "".join(parser.parts)
        text = re.sub(r"[ \t]+\n", "\n", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()

    @staticmethod
    def _parse_rtf(file_bytes: bytes) -> str:
        """极简 RTF → 文本（去除控制字与分组），仅做基础提取。"""
        text = FileParserService._decode_text(file_bytes)
        # 去掉 {\*...} 之类的可忽略分组
        text = re.sub(r"\{\\\*.*?\}", "", text, flags=re.DOTALL)
        # 段落结束
        text = text.replace("\\par", "\n")
        # 去掉十六进制转义与其余控制字
        text = re.sub(r"\\'[0-9a-fA-F]{2}", "", text)
        text = re.sub(r"\\[a-zA-Z]+-?\d* ?", "", text)
        text = text.replace("{", "").replace("}", "")
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()


# ═══════════════════════════════════════════════════════════════════════════
# 数据模型
# ═══════════════════════════════════════════════════════════════════════════

@dataclass
class TableRegion:
    """pymupdf 表格检测结果。"""
    x0: float
    y0: float
    x1: float
    y1: float
    markdown: str  # Markdown 表格字符串


@dataclass
class ImagePlacement:
    """图片位置信息 —— 对应 Java ImagePlacement。"""
    y: float  # 页面顶部向下 Y 坐标
    url: str  # 图片访问 URL


@dataclass
class PdfLine:
    """PDF 文本行 —— 对应 Java PdfLine。"""
    text: str
    font_size: float = 0
    is_bold: bool = False
    is_mono: bool = False
    y: Optional[float] = None

    # 表格列检测结果
    columns: Optional[List[str]] = None
    column_x: Optional[List[float]] = None

    # 特殊行标记
    is_page_break: bool = False
    is_image: bool = False
    is_table_markdown: bool = False

    # 原始 span 数据（用于列模板重分配）
    _raw_spans: Optional[List[dict]] = None

    @classmethod
    def create_page_break(cls) -> "PdfLine":
        return cls(text="__PAGE_BREAK__", is_page_break=True)

    @classmethod
    def create_image(cls, url: str) -> "PdfLine":
        return cls(text=f"![]({url})", is_image=True)
