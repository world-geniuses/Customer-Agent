"""产品知识 Excel 导入 / 导出 / 模板。

与客服知识导入分开：产品知识是全局的，列也不同（没有标题/优先级，
但有分类）。解析只负责把表格变成行数据，入库交给
``KnowledgeService.create_product_info``。
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, Optional, Sequence, Tuple

from service.knowledge_io import ParseResult, parse_enabled

COLUMN_NAME = "产品名称"
COLUMN_ALIASES = "别名"
COLUMN_CATEGORY = "分类"
COLUMN_TAGS = "标签"
COLUMN_CONTENT = "内容"
COLUMN_ENABLED = "启用"

STANDARD_HEADERS: Tuple[str, ...] = (
    COLUMN_NAME,
    COLUMN_ALIASES,
    COLUMN_CATEGORY,
    COLUMN_TAGS,
    COLUMN_CONTENT,
    COLUMN_ENABLED,
)

_HEADER_ALIASES: Dict[str, str] = {
    "产品名称": "name",
    "产品名": "name",
    "名称": "name",
    "name": "name",
    "别名": "aliases",
    "相似问法": "aliases",
    "aliases": "aliases",
    "分类": "category",
    "category": "category",
    "标签": "tags",
    "tags": "tags",
    "内容": "content",
    "产品知识": "content",
    "产品描述": "content",
    "content": "content",
    "启用": "enabled",
    "状态": "enabled",
    "enabled": "enabled",
}

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_FIRST_DATA_ROW = 2


def _normalize_header(value: Any) -> str:
    text = "" if value is None else str(value)
    text = text.strip().lower().replace(" ", "").replace("　", "")
    if "." in text:
        head, _, tail = text.rpartition(".")
        if head and tail.isdigit():
            text = head
    return text


def _cell(values: Sequence[Any], index: Optional[int]) -> str:
    if index is None or index >= len(values):
        return ""
    value = values[index]
    if value is None:
        return ""
    text = str(value).strip()
    return "" if text.lower() in {"nan", "nat", "none"} else text


def parse_rows(
    columns: Sequence[Any], records: Iterable[Sequence[Any]]
) -> ParseResult:
    mapping: Dict[str, int] = {}
    for index, raw in enumerate(columns):
        field_name = _HEADER_ALIASES.get(_normalize_header(raw))
        if field_name and field_name not in mapping:
            mapping[field_name] = index

    recognized = "name" in mapping
    result = ParseResult(
        layout="standard" if recognized else "legacy",
        header_recognized=recognized,
    )

    for offset, record in enumerate(records):
        row_number = _FIRST_DATA_ROW + offset
        values = list(record)
        name = _cell(values, mapping.get("name"))
        content = _cell(values, mapping.get("content"))
        aliases = _cell(values, mapping.get("aliases"))
        category = _cell(values, mapping.get("category"))
        tags = _cell(values, mapping.get("tags"))
        if not any([name, content, aliases, category, tags]):
            continue
        if not name:
            result.skipped.append((row_number, f"缺少{COLUMN_NAME}"))
            continue

        enabled = parse_enabled(
            values[mapping["enabled"]]
            if "enabled" in mapping and mapping["enabled"] < len(values)
            else None
        )
        if enabled is None:
            raw = _cell(values, mapping.get("enabled"))
            result.skipped.append((row_number, f"启用列无法识别：{raw}"))
            continue

        result.rows.append(
            {
                "name": name,
                "content": content or None,
                "aliases": aliases or None,
                "category": category or None,
                "tags": tags or None,
                "enabled": enabled,
            }
        )
    return result


def parse_workbook(filepath: str) -> ParseResult:
    import pandas as pd

    frame = pd.read_excel(filepath, header=0, dtype=str)
    frame = frame.where(pd.notna(frame), None)
    return parse_rows(
        list(frame.columns), frame.itertuples(index=False, name=None)
    )


def _write_text(worksheet, row: int, column: int, text: str):
    cell = worksheet.cell(row=row, column=column, value=text)
    if isinstance(text, str) and text[:1] in _FORMULA_PREFIXES:
        cell.data_type = "s"
    return cell


def _style_header(worksheet, headers: Sequence[str], widths: Sequence[int]) -> None:
    from openpyxl.styles import Alignment, Font, PatternFill

    fill = PatternFill("solid", fgColor="DDEBF7")
    for index, name in enumerate(headers, start=1):
        cell = worksheet.cell(row=1, column=index, value=name)
        cell.font = Font(bold=True)
        cell.fill = fill
        cell.alignment = Alignment(horizontal="center", vertical="center")
        worksheet.column_dimensions[cell.column_letter].width = widths[index - 1]
    worksheet.freeze_panes = "A2"


def export_workbook(filepath: str, items: Iterable[Any]) -> int:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "产品知识"
    _style_header(sheet, STANDARD_HEADERS, (30, 30, 16, 22, 70, 10))

    count = 0
    for offset, item in enumerate(items):
        row = 2 + offset
        _write_text(sheet, row, 1, str(getattr(item, "name", "") or ""))
        _write_text(sheet, row, 2, str(getattr(item, "aliases", "") or ""))
        _write_text(sheet, row, 3, str(getattr(item, "category", "") or ""))
        _write_text(sheet, row, 4, str(getattr(item, "tags", "") or ""))
        content_cell = _write_text(
            sheet, row, 5, str(getattr(item, "content", "") or "")
        )
        content_cell.alignment = Alignment(vertical="top", wrap_text=True)
        _write_text(
            sheet, row, 6, "是" if getattr(item, "enabled", True) else "否"
        )
        count += 1

    workbook.save(filepath)
    return count


_TEMPLATE_SAMPLES: Tuple[Tuple[str, ...], ...] = (
    (
        "XX 修护面霜 50ml",
        "小棕瓶;修护霜",
        "护肤",
        "面霜,修护",
        "成分：神经酰胺、角鲨烷\n功效：修护屏障，缓解干燥\n"
        "适用人群：干性及敏感肌\n使用方法：洁面后取适量涂抹",
        "是",
    ),
    (
        "氨基酸洗面奶 120g",
        "氨基酸洁面",
        "护肤",
        "洁面",
        "成分：氨基酸表活\n适用人群：所有肤质，敏感肌可用",
        "是",
    ),
)

_TEMPLATE_NOTES: Tuple[Tuple[str, str], ...] = (
    (COLUMN_NAME, "必填。产品名称，同一产品只维护一条。"),
    (
        COLUMN_ALIASES,
        "选填。买家可能使用的其他叫法，用分号或换行分隔。",
    ),
    (COLUMN_CATEGORY, "选填。产品分类，例如「护肤」。"),
    (COLUMN_TAGS, "选填。多个标签用逗号分隔。"),
    (
        COLUMN_CONTENT,
        "选填。产品本体知识：成分、功效、适用人群、使用方法、注意事项。",
    ),
    (COLUMN_ENABLED, "选填。填「是」或「否」，留空默认启用。"),
)


def write_template(filepath: str) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "产品知识"
    _style_header(sheet, STANDARD_HEADERS, (30, 30, 16, 22, 70, 10))

    for offset, sample in enumerate(_TEMPLATE_SAMPLES):
        for column, value in enumerate(sample, start=1):
            cell = _write_text(sheet, 2 + offset, column, value)
            if column == 5:
                cell.alignment = Alignment(vertical="top", wrap_text=True)

    notes = workbook.create_sheet("填写说明")
    notes.column_dimensions["A"].width = 16
    notes.column_dimensions["B"].width = 80
    title_cell = notes.cell(row=1, column=1, value="填写说明")
    title_cell.font = Font(bold=True, size=12)
    notes.cell(row=2, column=1, value="列名")
    notes.cell(row=2, column=2, value="说明")
    for cell in (
        notes.cell(row=2, column=1),
        notes.cell(row=2, column=2),
    ):
        cell.font = Font(bold=True)
    for offset, (name, description) in enumerate(_TEMPLATE_NOTES):
        notes.cell(row=3 + offset, column=1, value=name)
        notes.cell(row=3 + offset, column=2, value=description)

    tail = 3 + len(_TEMPLATE_NOTES) + 1
    for offset, line in enumerate(
        (
            "导入前请删除示例行（第 2、3 行），否则会被一并导入。",
            "表头名称请勿修改；列的先后顺序可以调整，导入按表头识别。",
            "产品知识是全局的，不区分店铺；链接通过「绑定产品」关联。",
            "同名产品不会被拒绝，但建议合并为一条，避免知识重复。",
        )
    ):
        notes.cell(row=tail + offset, column=1, value=f"{offset + 1}.")
        notes.cell(row=tail + offset, column=2, value=line)

    workbook.save(filepath)


__all__ = [
    "COLUMN_ALIASES",
    "COLUMN_CATEGORY",
    "COLUMN_CONTENT",
    "COLUMN_ENABLED",
    "COLUMN_NAME",
    "COLUMN_TAGS",
    "STANDARD_HEADERS",
    "ParseResult",
    "export_workbook",
    "parse_rows",
    "parse_workbook",
    "write_template",
]
