"""Product knowledge Excel parsing/export tests."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from service import product_io


def item(name="修护面霜", aliases="小棕瓶", category="护肤", tags="面霜", content="成分：神经酰胺"):
    return SimpleNamespace(
        name=name,
        aliases=aliases,
        category=category,
        tags=tags,
        content=content,
        enabled=True,
    )


class ProductParseTests(unittest.TestCase):
    def test_parse_standard_headers(self):
        result = product_io.parse_rows(
            ["产品名称", "别名", "分类", "标签", "内容", "启用"],
            [["修护面霜", "小棕瓶", "护肤", "面霜", "成分：神经酰胺", "是"]],
        )
        self.assertTrue(result.header_recognized)
        row = result.rows[0]
        self.assertEqual(row["name"], "修护面霜")
        self.assertEqual(row["aliases"], "小棕瓶")
        self.assertEqual(row["category"], "护肤")
        self.assertTrue(row["enabled"])

    def test_header_order_is_irrelevant(self):
        result = product_io.parse_rows(
            ["内容", "启用", "产品名称"],
            [["适合敏感肌", "否", "修护面霜"]],
        )
        self.assertEqual(result.rows[0]["name"], "修护面霜")
        self.assertFalse(result.rows[0]["enabled"])

    def test_missing_name_is_skipped(self):
        result = product_io.parse_rows(
            ["产品名称", "内容"],
            [["", "只有内容"], ["有名称", "内容"]],
        )
        self.assertEqual(len(result.rows), 1)
        self.assertEqual(result.skipped_count, 1)
        self.assertIn("产品名称", result.describe_skipped())

    def test_unrecognized_headers_are_reported(self):
        result = product_io.parse_rows(["甲", "乙"], [["x", "y"]])
        self.assertFalse(result.header_recognized)
        self.assertEqual(result.rows, [])


class ProductWorkbookTests(unittest.TestCase):
    def test_export_and_reimport_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "products.xlsx")
            count = product_io.export_workbook(
                path, [item(), item(name="控油洁面", aliases=None)]
            )
            self.assertEqual(count, 2)

            parsed = product_io.parse_workbook(path)
            self.assertEqual(len(parsed.rows), 2)
            self.assertEqual(parsed.rows[0]["name"], "修护面霜")
            self.assertEqual(parsed.rows[0]["aliases"], "小棕瓶")
            self.assertEqual(parsed.rows[1]["name"], "控油洁面")

    def test_template_can_be_parsed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "template.xlsx")
            product_io.write_template(path)
            parsed = product_io.parse_workbook(path)
            self.assertTrue(parsed.header_recognized)
            self.assertEqual(len(parsed.rows), 2)


if __name__ == "__main__":
    unittest.main()
