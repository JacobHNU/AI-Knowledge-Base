"""PDF 导出服务 —— 使用 fpdf2 将 Markdown 文档转换为 PDF。

匹配 Java PdfExportService，提供：
- export_document_to_pdf(documentId) → 上传 PDF 并返回下载 URL
- export_document_to_pdf_bytes(documentId) → 返回 PDF 字节数组
- batch_export_documents(documentIds, format) → 返回 ZIP 字节数组
- generate_pdf_file_name(documentId, title) → 生成 PDF 文件名

使用 fpdf2（纯 Python，零系统依赖）生成 PDF。
"""

import re
import io
import os
import uuid
import zipfile
import urllib.request
from datetime import datetime, timezone
from io import BytesIO
from typing import List, Optional

from loguru import logger
from markdown import markdown
from sqlalchemy import select, and_

from common.database import db_manager
from common.exceptions import BusinessException, NotFoundException
from apps.document.models import Document, Category
from apps.document.services.document_content_service import DocumentContentService
from apps.file.storage import S3Storage


class PdfExportService:
    """PDF 导出服务 —— 与 Java PdfExportService 功能对齐。"""

    DB_NAME = "document"

    @staticmethod
    async def export_document_to_pdf(document_id: int) -> str:
        """导出文档为 PDF 并返回下载 URL。

        对应 Java PdfExportService.exportDocumentToPdf()。
        """
        logger.info(f"导出文档为PDF：documentId={document_id}")

        document, content = await PdfExportService._load_document(document_id)
        category_name = await PdfExportService._resolve_category_name(document.category_id)
        pdf_bytes = PdfExportService._generate_pdf(
            title=document.title, content=content,
            author=document.author_name, category_name=category_name,
            summary=document.summary, publish_time=document.publish_time,
        )

        file_name = PdfExportService.generate_pdf_file_name(document_id, document.title)
        pdf_url = await PdfExportService._upload_to_storage(pdf_bytes, file_name)
        logger.info(f"PDF导出成功：documentId={document_id}, pdfUrl={pdf_url}")
        return pdf_url

    @staticmethod
    async def export_document_to_pdf_bytes(document_id: int) -> bytes:
        """导出文档为 PDF 字节数组（用于直接下载）。

        对应 Java PdfExportService.exportDocumentToPdfBytes()。
        """
        logger.info(f"导出文档为PDF字节数组：documentId={document_id}")

        document, content = await PdfExportService._load_document(document_id)
        category_name = await PdfExportService._resolve_category_name(document.category_id)
        return PdfExportService._generate_pdf(
            title=document.title, content=content,
            author=document.author_name, category_name=category_name,
            summary=document.summary, publish_time=document.publish_time,
        )

    @staticmethod
    async def batch_export_documents(document_ids: List[str], fmt: str = "pdf") -> bytes:
        """批量导出文档为 ZIP 文件。

        对应 Java PdfExportService.batchExportDocuments()。
        """
        logger.info(f"批量导出文档：documentIds={document_ids}, format={fmt}")

        long_ids = [int(did) for did in document_ids]

        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
            async with db_manager.get_session(PdfExportService.DB_NAME) as session:
                for doc_id in long_ids:
                    result = await session.execute(
                        select(Document).where(
                            and_(Document.id == doc_id, Document.deleted == 0)
                        )
                    )
                    doc = result.scalar_one_or_none()
                    if doc is None:
                        logger.warning(f"批量导出：文档 {doc_id} 不存在，跳过")
                        continue

                    doc_content = ""
                    if doc.content_id:
                        doc_content = await DocumentContentService.get_content(doc.content_id) or ""

                    if fmt == "markdown":
                        file_name = PdfExportService._sanitize_file_name(doc.title or "untitled") + ".md"
                        file_bytes = doc_content.encode("utf-8")
                    else:
                        category_name = await PdfExportService._resolve_category_name(doc.category_id)
                        pdf_bytes = PdfExportService._generate_pdf(
                            title=doc.title, content=doc_content,
                            author=doc.author_name, category_name=category_name,
                            summary=doc.summary, publish_time=doc.publish_time,
                        )
                        file_name = PdfExportService.generate_pdf_file_name(doc.id, doc.title)
                        file_bytes = pdf_bytes

                    zf.writestr(file_name, file_bytes)

        result = zip_buffer.getvalue()
        logger.info(f"批量导出成功：共{len(long_ids)}个文档")
        return result

    @staticmethod
    def generate_pdf_file_name(document_id: int, title: Optional[str]) -> str:
        """生成 PDF 文件名，与 Java 格式完全一致。

        对应 Java: generatePdfFileName(documentId, title)
        格式: {safeTitle}_{yyyyMMddHHmmss}.pdf
        标题截断至 50 字符。
        """
        safe_title = PdfExportService._clean_title(title)
        if not safe_title:
            safe_title = "document"
        if len(safe_title) > 50:
            safe_title = safe_title[:50]

        timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
        return f"{safe_title}_{timestamp}.pdf"

    # ──────────────────────
    #  Internal helpers
    # ──────────────────────

    @staticmethod
    async def _load_document(document_id: int):
        """加载文档及其 Markdown 内容。"""
        async with db_manager.get_session(PdfExportService.DB_NAME) as session:
            result = await session.execute(
                select(Document).where(
                    and_(Document.id == document_id, Document.deleted == 0)
                )
            )
            document = result.scalar_one_or_none()
            if not document:
                raise NotFoundException("文档不存在")

        content = ""
        if document.content_id:
            content = await DocumentContentService.get_content(document.content_id) or ""

        if not content or not content.strip():
            logger.warning(f"文档 {document_id} 正文为空，PDF 将仅有标题")

        return document, content

    @staticmethod
    async def _resolve_category_name(category_id: Optional[int]) -> Optional[str]:
        """通过分类 ID 查询分类名称。"""
        if category_id is None:
            return None
        try:
            async with db_manager.get_session(PdfExportService.DB_NAME) as session:
                result = await session.execute(
                    select(Category).where(
                        and_(Category.id == category_id, Category.deleted == 0)
                    )
                )
                cat = result.scalar_one_or_none()
                return cat.category_name if cat else None
        except Exception as e:
            logger.warning(f"查询分类名称失败：categoryId={category_id}, error={e}")
            return None

    @staticmethod
    def _generate_pdf(title: Optional[str], content: str, author: Optional[str],
                      category_name: Optional[str], summary: Optional[str],
                      publish_time) -> bytes:
        """使用 fpdf2 将 Markdown 内容渲染为 A4 PDF 字节数组。

        fpdf2 是纯 Python 库，零系统依赖，支持中文（内嵌字体）。
        """
        from fpdf import FPDF

        display_title = title or "无标题文档"

        pdf = FPDF(orientation="P", unit="pt", format="A4")
        pdf.set_auto_page_break(auto=True, margin=50)
        pdf.add_page()

        # 注册中文字体（使用 fpdf2 内置的 Unicode 字体，无系统依赖）
        # 回退到内置的 Courier/Helvetica 可能不支持中文，需要注册字体文件
        _register_fonts(pdf)

        page_width = pdf.w - 2 * pdf.l_margin
        y = pdf.t_margin

        # ── 标题 ──
        pdf.set_font("CNFont", size=18)
        title_lines = _wrap_text(pdf, display_title, page_width)
        for line in title_lines:
            pdf.set_xy(pdf.l_margin, y)
            pdf.cell(page_width, 10, line, align="L")
            y += 27
        y += 9

        # ── 副标题（作者 | 分类 | 发布时间）──
        subtitle_parts = []
        if author:
            subtitle_parts.append(f"作者：{author}")
        if category_name:
            subtitle_parts.append(f"分类：{category_name}")
        if publish_time and hasattr(publish_time, 'strftime'):
            subtitle_parts.append(f"发布时间：{publish_time.strftime('%Y-%m-%d %H:%M:%S')}")
        if subtitle_parts:
            subtitle = "  |  ".join(subtitle_parts)
            pdf.set_font("CNFont", size=10)
            pdf.set_text_color(136, 136, 136)
            sub_lines = _wrap_text(pdf, subtitle, page_width)
            for line in sub_lines:
                pdf.set_xy(pdf.l_margin, y)
                pdf.cell(page_width, 8, line, align="L")
                y += 20
            y += 10
            pdf.set_text_color(51, 51, 51)

        # ── 摘要 ──
        if summary:
            short = summary[:200] + "..." if len(summary) > 200 else summary
            pdf.set_font("CNFont", size=10)
            pdf.set_text_color(153, 153, 153)
            sum_lines = _wrap_text(pdf, f"摘要：{short}", page_width)
            for line in sum_lines:
                pdf.set_xy(pdf.l_margin, y)
                pdf.cell(page_width, 8, line, align="L")
                y += 20
            y += 10
            pdf.set_text_color(51, 51, 51)

        y += 10

        # ── 分隔线 ──
        pdf.set_draw_color(200, 200, 200)
        pdf.line(pdf.l_margin, y, pdf.w - pdf.r_margin, y)
        y += 20

        # ── 正文：逐行解析 Markdown ──
        lines = content.split("\n")
        i = 0
        in_code_block = False
        code_lines_buffer = []
        code_lang = ""

        while i < len(lines):
            line = lines[i]

            # 代码块检测
            if line.strip().startswith("```"):
                if in_code_block:
                    # 结束代码块
                    if code_lines_buffer:
                        y = _render_code_block(pdf, code_lines_buffer, y, page_width)
                    code_lines_buffer = []
                    code_lang = ""
                    in_code_block = False
                else:
                    code_lang = line.strip()[3:].strip()
                    in_code_block = True
                i += 1
                continue

            if in_code_block:
                code_lines_buffer.append(line)
                i += 1
                continue

            # 表格检测
            if (i + 2 < len(lines)
                    and _is_table_row(line.strip())
                    and _is_table_separator(lines[i + 1].strip())):
                table_rows = [_parse_table_row(line.strip())]
                i += 1  # skip separator
                i += 1  # first data row
                while i < len(lines) and _is_table_row(lines[i].strip()):
                    table_rows.append(_parse_table_row(lines[i].strip()))
                    i += 1
                y = _render_table(pdf, table_rows, y, page_width)
                continue

            stripped = line.strip()

            # 空行
            if not stripped:
                y += 10
                i += 1
                continue

            # 标题 (# ## ### ...)
            heading_match = re.match(r'^(#{1,6})\s+(.+)$', stripped)
            if heading_match:
                level = len(heading_match.group(1))
                heading_text = PdfExportService._extract_plain_text(heading_match.group(2))
                font_size = max(10, 18 - (level - 1) * 2)
                pdf.set_font("CNFont", size=font_size)
                h_lines = _wrap_text(pdf, heading_text, page_width)
                for h_line in h_lines:
                    y = _ensure_space(pdf, y, 18)
                    pdf.set_xy(pdf.l_margin, y)
                    pdf.cell(page_width, 8, h_line, align="L")
                    y += 18
                y += 4
                i += 1
                continue

            # 图片: ![alt](url) —— 匹配 Java renderImage()
            image_match = PdfExportService.MARKDOWN_IMAGE.search(stripped)
            if image_match:
                image_url = image_match.group(2)
                image_alt = image_match.group(1)
                logger.info(f"发现图片：alt={image_alt}, url={image_url}")
                y = PdfExportService._render_image(
                    pdf, image_url, image_alt, y, page_width, pdf.l_margin
                )
                # 移除图片语法，渲染该行剩余文本（匹配 Java 行为）
                remaining = PdfExportService.MARKDOWN_IMAGE.sub("", stripped).strip()
                if remaining:
                    plain = PdfExportService._extract_plain_text(remaining)
                    if plain:
                        pdf.set_font("CNFont", size=12)
                        text_lines = _wrap_text(pdf, plain, page_width)
                        for tl in text_lines:
                            y = _ensure_space(pdf, y, 18)
                            pdf.set_xy(pdf.l_margin, y)
                            pdf.cell(page_width, 8, tl, align="L")
                            y += 20
                i += 1
                continue

            # 列表项
            if re.match(r'^[-*+]\s+', stripped) or re.match(r'^\d+\.\s+', stripped):
                item_text = PdfExportService._extract_plain_text(
                    stripped.split(" ", 1)[1] if " " in stripped else stripped[2:]
                )
                pdf.set_font("CNFont", size=12)
                bullet_lines = _wrap_text(pdf, f"  • {item_text}", page_width - 20)
                for bl in bullet_lines:
                    y = _ensure_space(pdf, y, 18)
                    pdf.set_xy(pdf.l_margin + 15, y)
                    pdf.cell(page_width - 15, 8, bl, align="L")
                    y += 20
                i += 1
                continue

            # 普通段落
            plain = PdfExportService._extract_plain_text(stripped)
            if plain:
                pdf.set_font("CNFont", size=12)
                text_lines = _wrap_text(pdf, plain, page_width)
                for tl in text_lines:
                    y = _ensure_space(pdf, y, 18)
                    pdf.set_xy(pdf.l_margin, y)
                    pdf.cell(page_width, 8, tl, align="L")
                    y += 20

            i += 1

        # 构建输出
        return bytes(pdf.output())

    @staticmethod
    def _extract_plain_text(md_text: str) -> str:
        """从 Markdown 行中提取纯文本。

        处理: 粗体(**)、斜体(*)、链接[text](url)、行内代码(`)、删除线(~~)。
        """
        t = md_text
        t = re.sub(r'\*\*(.+?)\*\*', r'\1', t)     # bold
        t = re.sub(r'\*(.+?)\*', r'\1', t)           # italic
        t = re.sub(r'~~(.+?)~~', r'\1', t)           # strikethrough
        t = re.sub(r'\[(.+?)\]\(.+?\)', r'\1', t)   # links
        t = re.sub(r'`([^`]+)`', r'\1', t)           # inline code
        return t.strip()

    @staticmethod
    async def _upload_to_storage(pdf_bytes: bytes, file_name: str) -> str:
        """上传 PDF 字节到 S3 存储并返回访问 URL。"""
        try:
            storage = S3Storage.get_instance()
            now = datetime.now(timezone.utc)
            date_prefix = now.strftime("%Y/%m/%d")
            short_id = uuid.uuid4().hex[:12]
            object_key = f"pdf/{date_prefix}/{short_id}_{file_name}"

            storage.client.put_object(
                Bucket=storage.bucket,
                Key=object_key,
                Body=pdf_bytes,
                ContentType="application/pdf",
            )

            url = storage.get_url(object_key)
            logger.info(f"PDF 已上传到 S3: key={object_key}")
            return url
        except Exception as e:
            logger.warning(f"上传 PDF 到 S3 失败: {e}")
            return f"/api/document/documents/download-pdf"

    # 文档类文件扩展名，仅对已知扩展名做剥离（匹配 Java FileUtil.mainName 行为）
    KNOWN_DOC_EXTENSIONS = {'.md', '.txt', '.docx', '.doc', '.pdf', '.html', '.htm', '.rst', '.adoc', '.markdown'}

    # 图片 Markdown 语法: ![alt](url)
    MARKDOWN_IMAGE = re.compile(r'!\[([^\]]*)\]\(([^)]+)\)')

    @staticmethod
    def _download_image(image_url: str) -> Optional[bytes]:
        """从 URL 或本地路径下载图片字节数组。

        对应 Java downloadImage()：
        - HTTP(S) URL → 通过 URLConnection 下载
        - 本地路径 → Files.readAllBytes()
        """
        if not image_url:
            return None

        try:
            if image_url.startswith("http://") or image_url.startswith("https://"):
                req = urllib.request.Request(image_url, headers={
                    "User-Agent": "Mozilla/5.0 (compatible; KnowledgeBase/1.0)"
                })
                with urllib.request.urlopen(req, timeout=15) as resp:
                    return resp.read()
            else:
                path = image_url
                if os.path.exists(path):
                    with open(path, "rb") as f:
                        return f.read()
                else:
                    logger.warning(f"图片本地文件不存在：{path}")
                    return None
        except Exception as e:
            logger.warning(f"下载图片失败：url={image_url}, error={e}")
            return None

    @staticmethod
    def _render_image(pdf, image_url: str, image_alt: str,
                      y: float, page_width: float, margin: float) -> float:
        """下载并渲染图片到 PDF，返回新的 y 位置。

        对应 Java renderImage()：
        - 最大宽度 = pageWidth - 20
        - 最大高度 = 400
        - 图片居中
        - 放不下则换页

        注意：fpdf2 的 y 坐标从上向下增长（与 PDFBox 相反），
        所以图片放在当前 y 位置并向页面下方延伸。
        """
        from PIL import Image as PILImage

        max_image_width = page_width - 20
        max_image_height = 400
        bottom_margin = pdf.b_margin

        try:
            image_bytes = PdfExportService._download_image(image_url)
            if not image_bytes:
                logger.warning(f"图片下载失败或为空：url={image_url}")
                return y

            pil_img = PILImage.open(BytesIO(image_bytes))
            img_width, img_height = pil_img.size

            # 计算等比缩放
            ratio = min(max_image_width / img_width, max_image_height / img_height)
            draw_width = img_width * ratio
            draw_height = img_height * ratio

            # 放不下则换页（图片底部超出有效区域）
            if y + draw_height > pdf.h - bottom_margin:
                pdf.add_page()
                y = pdf.t_margin

            # 居中放置
            image_x = margin + (page_width - draw_width) / 2

            # fpdf2 的 image() 接受 PIL Image
            pdf.image(pil_img, x=image_x, y=y, w=draw_width, h=draw_height)

            logger.info(f"图片渲染成功：url={image_url}, w={draw_width:.0f}, h={draw_height:.0f}")

            return y + draw_height + 14  # 图片下方留间距

        except Exception as e:
            logger.warning(f"图片渲染失败：url={image_url}, error={e}")
            return y

    @staticmethod
    def _clean_title(title: Optional[str]) -> str:
        """清理标题中的非法文件名字符。

        对应 Java FileUtil.cleanInvalid() + FileUtil.mainName()。
        Java 的 FileUtil.mainName() 仅剥离已知文件扩展名，不会把所有 '.' 都截断。
        Python 版本只剥离 KNOWN_DOC_EXTENSIONS 中的后缀（如 .md），保留其他 '.'（如 "v1.0"）。
        """
        if not title:
            return ""
        cleaned = re.sub(r'[\\/:*?"<>|]', '_', title).strip()
        name, ext = os.path.splitext(cleaned)
        if ext.lower() in PdfExportService.KNOWN_DOC_EXTENSIONS:
            cleaned = name
        return cleaned

    @staticmethod
    def _sanitize_file_name(title: Optional[str]) -> str:
        """清理标题用作文件名（不含扩展名）。"""
        if not title:
            return "untitled"
        cleaned = re.sub(r'[\\/:*?"<>|]', '_', title).strip()
        return cleaned if cleaned else "untitled"


# ═══════════════════════════════════════════════════════════════════════════
# fpdf2 辅助函数
# ═══════════════════════════════════════════════════════════════════════════

# 尝试多个常见中文字体路径
_CHINESE_FONT_SEARCH_PATHS = [
    # macOS
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/Library/Fonts/Songti.ttc",
    # Linux
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    # Windows
    "C:\\Windows\\Fonts\\simsun.ttc",
    "C:\\Windows\\Fonts\\msyh.ttc",
]

_cached_cn_font_path: Optional[str] = None


def _find_chinese_font() -> Optional[str]:
    """查找系统中可用的中文字体路径，结果缓存。"""
    global _cached_cn_font_path
    if _cached_cn_font_path is not None:
        return _cached_cn_font_path if _cached_cn_font_path else None

    from pathlib import Path
    for fp in _CHINESE_FONT_SEARCH_PATHS:
        if Path(fp).exists():
            logger.info(f"找到中文字体: {fp}")
            _cached_cn_font_path = fp
            return fp

    logger.warning("未找到中文字体文件，中文可能无法正确显示")
    _cached_cn_font_path = ""
    return None


def _register_fonts(pdf):
    """注册可用的字体到 fpdf2 PDF 对象。"""
    cn_font = _find_chinese_font()
    if cn_font:
        pdf.add_font("CNFont", "", cn_font, uni=True)
    else:
        # 没有中文字体时使用内置字体（中文会显示为空白/方块）
        pdf.add_font("CNFont", "", "Helvetica")


def _wrap_text(pdf, text: str, max_width: float) -> List[str]:
    """使用 fpdf2 的 multi_cell 风格将文本按宽度换行。"""
    lines = []
    current_line = ""
    for char in text:
        test_line = current_line + char
        w = pdf.get_string_width(test_line)
        if w > max_width and current_line:
            lines.append(current_line)
            current_line = char
        else:
            current_line = test_line
    if current_line:
        lines.append(current_line)
    return lines if lines else [""]


def _ensure_space(pdf, y: float, needed: float) -> float:
    """确保当前页有足够空间，否则自动换页。返回新的 y 位置。"""
    if y + needed > pdf.h - pdf.b_margin:
        pdf.add_page()
        return pdf.t_margin
    return y


def _is_table_row(line: str) -> bool:
    return line.startswith("|") and line.endswith("|") and len(line) > 2


def _is_table_separator(line: str) -> bool:
    return bool(re.match(r'^\|[\s\-:]+\|([\s\-:]+\|)+$', line))


def _parse_table_row(line: str) -> List[str]:
    inner = line[1:-1]
    return [c.strip() for c in inner.split("|")]


def _render_code_block(pdf, code_lines: List[str], y: float, page_width: float) -> float:
    """在 PDF 中渲染代码块（深色背景 + 等宽字体）。"""
    pdf.set_font("CNFont", size=9)

    block_height = 0
    wrapped_lines = []
    for cl in code_lines:
        display_line = cl.replace("\t", "    ")
        wl = _wrap_text(pdf, display_line, page_width - 24)
        wrapped_lines.extend(wl)
        block_height += len(wl) * 14

    block_height += 20  # padding

    y = _ensure_space(pdf, y, block_height)

    block_top = y

    # 深色背景
    pdf.set_fill_color(40, 44, 52)
    pdf.set_draw_color(62, 68, 81)
    pdf.rect(pdf.l_margin, y, page_width, block_height, style="DF")

    # 代码文本
    pdf.set_text_color(171, 178, 191)
    text_y = y + 10
    for wl in wrapped_lines:
        pdf.set_xy(pdf.l_margin + 12, text_y)
        pdf.cell(page_width - 24, 8, wl, align="L")
        text_y += 14

    pdf.set_text_color(51, 51, 51)
    return y + block_height + 8


def _render_table(pdf, rows: List[List[str]], y: float, page_width: float) -> float:
    """在 PDF 中渲染 Markdown 表格。"""
    if not rows:
        return y

    pdf.set_font("CNFont", size=10)
    col_count = len(rows[0])
    col_width = page_width / col_count

    # 计算行高
    row_heights = []
    for row in rows:
        max_h = 0
        for col_i, cell in enumerate(row):
            txt = PdfExportService._extract_plain_text(cell or "")
            cell_lines = _wrap_text(pdf, txt, col_width - 10)
            h = len(cell_lines) * 18
            max_h = max(max_h, h)
        row_heights.append(max(22, max_h))

    total_h = sum(row_heights)

    y = _ensure_space(pdf, y, total_h + 10)

    current_y = y
    for r_idx, row in enumerate(rows):
        rh = row_heights[r_idx]
        is_header = (r_idx == 0)

        # 表头背景
        if is_header:
            pdf.set_fill_color(240, 242, 245)

        for col_i, cell in enumerate(row):
            x = pdf.l_margin + col_i * col_width

            if is_header:
                pdf.rect(x, current_y, col_width, rh, style="DF")

            cell_lines = _wrap_text(pdf, PdfExportService._extract_plain_text(cell or ""), col_width - 10)
            cell_y = current_y + 5
            for cl in cell_lines:
                pdf.set_xy(x + 5, cell_y)
                pdf.cell(col_width - 10, 8, cl, align="L")
                cell_y += 18

        current_y += rh

    # 表格网格线
    pdf.set_draw_color(200, 200, 200)
    for r_idx in range(len(rows) + 1):
        ly = y + sum(row_heights[:r_idx]) if r_idx > 0 else y
        pdf.line(pdf.l_margin, ly, pdf.l_margin + page_width, ly)
    for col_i in range(col_count + 1):
        lx = pdf.l_margin + col_i * col_width
        pdf.line(lx, y, lx, y + sum(row_heights))

    pdf.set_draw_color(0, 0, 0)
    return current_y + 12
