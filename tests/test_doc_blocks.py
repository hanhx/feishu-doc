import os
import sys
import unittest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS_DIR = os.path.join(ROOT_DIR, "scripts")
sys.path.insert(0, SCRIPTS_DIR)

from fd_modules.doc_blocks import (
    block_to_md,
    extract_styled_text,
    extract_text,
    table_block_to_md,
)


def make_run(content, **style):
    run = {"content": content}
    if style:
        run["text_element_style"] = style
    return {"text_run": run}


class DocBlocksStyledTextTests(unittest.TestCase):
    def test_table_block_preserves_colors_and_strikethrough(self):
        block_map = {
            "c1": {"block_id": "c1", "block_type": 32, "children": ["t1"]},
            "t1": {"block_id": "t1", "block_type": 2, "text": {"elements": [make_run("列A")]}},
            "c2": {"block_id": "c2", "block_type": 32, "children": ["t2"]},
            "t2": {"block_id": "t2", "block_type": 2, "text": {"elements": [make_run("列B")]}},
            "c3": {"block_id": "c3", "block_type": 32, "children": ["t3"]},
            "t3": {"block_id": "t3", "block_type": 2, "text": {"elements": [make_run("列C")]}},
            "c4": {"block_id": "c4", "block_type": 32, "children": ["t4"]},
            "t4": {
                "block_id": "t4",
                "block_type": 2,
                "text": {
                    "elements": [
                        make_run("22212"),
                        make_run("3订单", background_color=8),
                    ]
                },
            },
            "c5": {"block_id": "c5", "block_type": 32, "children": ["t5"]},
            "t5": {
                "block_id": "t5",
                "block_type": 2,
                "text": {"elements": [make_run("123123", strikethrough=True)]},
            },
            "c6": {"block_id": "c6", "block_type": 32, "children": ["t6"]},
            "t6": {
                "block_id": "t6",
                "block_type": 2,
                "text": {
                    "elements": [
                        make_run("端"),
                        make_run("到端", text_color=3),
                    ]
                },
            },
            "c7": {"block_id": "c7", "block_type": 32, "children": ["t7"]},
            "t7": {
                "block_id": "t7",
                "block_type": 2,
                "text": {
                    "elements": [
                        make_run("组合", text_color=1, background_color=4, strikethrough=True),
                    ]
                },
            },
            "c8": {"block_id": "c8", "block_type": 32, "children": ["t8"]},
            "t8": {"block_id": "t8", "block_type": 2, "text": {"elements": [make_run("普通")]}},
            "c9": {"block_id": "c9", "block_type": 32, "children": ["t9"]},
            "t9": {"block_id": "t9", "block_type": 2, "text": {"elements": [make_run("")]}},
        }
        table_block = {
            "block_id": "tbl",
            "block_type": 31,
            "table": {
                "property": {"row_size": 3, "column_size": 3},
                "cells": ["c1", "c2", "c3", "c4", "c5", "c6", "c7", "c8", "c9"],
            },
        }
        md = table_block_to_md(table_block, block_map)
        expected = "\n".join([
            "| 列A | 列B | 列C |",
            "| --- | --- | --- |",
            "| 22212[底色:深红]3订单[/底色] | ~~123123~~ | 端[字色:黄]到端[/字色] |",
            "| ~~[底色:浅绿][字色:红]组合[/字色][/底色]~~ | 普通 |  |",
        ])
        self.assertEqual(md, expected)

    def test_adjacent_same_style_runs_merge_regardless_of_other_flags(self):
        elements = [
            make_run("第一段", text_color=5, bold=True),
            make_run("第二段", text_color=5, bold=False, italic=True),
            make_run("普通", bold=True),
        ]
        self.assertEqual(extract_styled_text(elements), "[字色:蓝]第一段第二段[/字色]普通")

    def test_whitespace_only_and_leading_trailing_spaces(self):
        elements = [
            make_run("   ", text_color=1, background_color=2, strikethrough=True),
            make_run("  前后空格  ", text_color=4),
        ]
        self.assertEqual(extract_styled_text(elements), "     [字色:绿]前后空格[/字色]  ")

    def test_unknown_and_ignored_color_enum_values(self):
        elements = [
            make_run("未知", text_color=99, background_color=88),
            make_run("忽略", text_color=0, background_color=None, strikethrough=False),
            make_run("布尔忽略", text_color=True, background_color=False),
        ]
        self.assertEqual(
            extract_styled_text(elements),
            "[底色:颜色88][字色:颜色99]未知[/字色][/底色]忽略布尔忽略",
        )

    def test_block_to_md_styles_body_and_keeps_headings_and_code_plain(self):
        styled_elements = [make_run("重要", text_color=1, background_color=3, strikethrough=True)]
        expected_styled = "~~[底色:浅黄][字色:红]重要[/字色][/底色]~~"

        self.assertEqual(block_to_md({"block_type": 2, "text": {"elements": styled_elements}}), expected_styled)
        self.assertEqual(block_to_md({"block_type": 12, "bullet": {"elements": styled_elements}}), f"- {expected_styled}")
        self.assertEqual(block_to_md({"block_type": 13, "ordered": {"elements": styled_elements}}), f"1. {expected_styled}")
        self.assertEqual(block_to_md({"block_type": 15, "quote": {"elements": styled_elements}}), f"> {expected_styled}")
        self.assertEqual(
            block_to_md({"block_type": 17, "todo": {"elements": styled_elements, "style": {"done": True}}}),
            f"- [x] {expected_styled}",
        )

        callout_map = {
            "co": {"block_id": "co", "block_type": 19, "children": ["co_p"]},
            "co_p": {"block_id": "co_p", "block_type": 2, "text": {"elements": styled_elements}},
        }
        self.assertEqual(block_to_md(callout_map["co"], callout_map), f"> {expected_styled}")

        # Page title, headings 1..9, and code blocks remain plain text
        self.assertEqual(block_to_md({"block_type": 1, "page": {"elements": styled_elements}}), "# 重要")
        for level in range(1, 10):
            block = {"block_type": level + 2, f"heading{level}": {"elements": styled_elements}}
            self.assertEqual(block_to_md(block), f"{'#' * level} 重要")
        code_block = {"block_type": 14, "code": {"elements": styled_elements, "style": {"language": 48}}}
        self.assertEqual(block_to_md(code_block), "```Python\n重要\n```")

    def test_extract_text_remains_plain_for_anchor_and_diff_sync(self):
        elements = [
            make_run("端"),
            make_run("到端", text_color=3, background_color=8, strikethrough=True),
        ]
        self.assertEqual(extract_text(elements), "端到端")

    def test_table_cell_escapes_pipe_and_newline_inside_styled_text(self):
        block_map = {
            "c1": {"block_id": "c1", "block_type": 32, "children": ["t1"]},
            "t1": {"block_id": "t1", "block_type": 2, "text": {"elements": [make_run("标题")]}},
            "c2": {"block_id": "c2", "block_type": 32, "children": ["t2"]},
            "t2": {"block_id": "t2", "block_type": 2, "text": {"elements": [make_run("a|b\nc", text_color=1)]}},
        }
        table_block = {
            "block_id": "tbl",
            "block_type": 31,
            "table": {"property": {"row_size": 2, "column_size": 1}, "cells": ["c1", "c2"]},
        }
        md = table_block_to_md(table_block, block_map)
        self.assertEqual(md, "| 标题 |\n| --- |\n| [字色:红]a\\|b<br>c[/字色] |")


if __name__ == "__main__":
    unittest.main()
