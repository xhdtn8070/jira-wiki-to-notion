from __future__ import annotations

import sys
import unittest
from pathlib import Path


SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from normalize_confluence_page import parse_storage_body  # noqa: E402
from validate_existing import analyze_document, build_source_fidelity_findings, ordered_missing_headings  # noqa: E402


STANDALONE_UI_TAB_STORAGE = """
<h2>마일스톤 및 일정</h2>
<ac:structured-macro ac:name="ui-tab" ac:schema-version="1">
  <ac:parameter ac:name="title">마일스톤 및 일정</ac:parameter>
  <ac:rich-text-body>
    <h3>Time-line</h3>
    <table class="wrapped relative-table">
      <tbody>
        <tr>
          <th>구분</th>
          <th>8월</th>
        </tr>
        <tr>
          <td class="highlight-#abf5d1" data-highlight-colour="#abf5d1"><strong>PHASE#1</strong></td>
          <td class="highlight-#ffe380" data-highlight-colour="#ffe380"><br /></td>
        </tr>
      </tbody>
    </table>
  </ac:rich-text-body>
</ac:structured-macro>
""".strip()

UI_TABS_WITH_COLORED_TABLE_STORAGE = """
<h2>거래전표</h2>
<h3>: 고객의 구매 요청 및 매출 발생 기준 데이터</h3>
<ac:structured-macro ac:name="ui-tabs" ac:schema-version="1">
  <ac:rich-text-body>
    <ac:structured-macro ac:name="ui-tab" ac:schema-version="1">
      <ac:parameter ac:name="title">거래전표</ac:parameter>
      <ac:rich-text-body>
        <table>
          <tbody>
            <tr>
              <th>컬럼</th>
              <th>설명</th>
            </tr>
            <tr>
              <td class="highlight-#abf5d1" data-highlight-colour="#abf5d1">매출 판별 코드</td>
              <td class="highlight-#abf5d1" data-highlight-colour="#abf5d1">영업매출 구분</td>
            </tr>
          </tbody>
        </table>
      </ac:rich-text-body>
    </ac:structured-macro>
  </ac:rich-text-body>
</ac:structured-macro>
""".strip()

LAYOUT_WITH_COLORED_TABLE_STORAGE = """
<ac:layout>
  <ac:layout-section ac:type="single">
    <ac:layout-cell>
      <h2><strong>통합관리자 권한</strong></h2>
      <table class="relative-table wrapped">
        <thead>
          <tr>
            <th class="highlight-#172b4d" data-highlight-colour="#172b4d">메뉴</th>
            <th class="highlight-#5243aa" data-highlight-colour="#5243aa">역할</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>대시보드</td>
            <td>서비스 운영자</td>
          </tr>
        </tbody>
      </table>
    </ac:layout-cell>
  </ac:layout-section>
</ac:layout>
""".strip()


class PipelineRegressionTests(unittest.TestCase):
    def test_normalize_extracts_semantic_colors_from_standalone_ui_tab_body(self) -> None:
        normalized = parse_storage_body(STANDALONE_UI_TAB_STORAGE)

        colored_tables = [table for table in normalized["tables"] if table.get("has_semantic_color")]
        self.assertEqual(len(colored_tables), 1)
        self.assertEqual(colored_tables[0].get("section"), "Time-line")
        self.assertEqual(set(colored_tables[0].get("palette", [])), {"green_bg", "yellow_bg"})

    def test_validation_flags_raw_color_markers_lost_before_normalization(self) -> None:
        normalized_source = {
            "summary": "",
            "sections": [],
            "tables": [],
            "links": [],
            "attachment_refs": [],
            "image_candidates": [],
        }
        notion_info = analyze_document("# Dummy\n")
        source_page_payload = {
            "page": {
                "body": {
                    "storage": {
                        "value": STANDALONE_UI_TAB_STORAGE,
                    }
                }
            }
        }

        findings = build_source_fidelity_findings(normalized_source, notion_info, source_page_payload)

        self.assertIn("source_normalization_color_markers_lost", {finding["code"] for finding in findings})

    def test_normalize_collects_tables_nested_inside_tabs(self) -> None:
        normalized = parse_storage_body(UI_TABS_WITH_COLORED_TABLE_STORAGE)

        colored_tables = [table for table in normalized["tables"] if table.get("has_semantic_color")]
        self.assertEqual(len(colored_tables), 1)
        self.assertEqual(colored_tables[0].get("section"), ": 고객의 구매 요청 및 매출 발생 기준 데이터")
        self.assertEqual(set(colored_tables[0].get("palette", [])), {"green_bg"})

    def test_validation_does_not_flag_normalization_loss_when_colors_survive(self) -> None:
        normalized_source = parse_storage_body(STANDALONE_UI_TAB_STORAGE)
        notion_info = analyze_document("# Dummy\n")
        source_page_payload = {
            "page": {
                "body": {
                    "storage": {
                        "value": STANDALONE_UI_TAB_STORAGE,
                    }
                }
            }
        }

        findings = build_source_fidelity_findings(normalized_source, notion_info, source_page_payload)

        self.assertNotIn("source_normalization_color_markers_lost", {finding["code"] for finding in findings})

    def test_normalize_collects_tables_inside_layout_sections(self) -> None:
        normalized = parse_storage_body(LAYOUT_WITH_COLORED_TABLE_STORAGE)

        colored_tables = [table for table in normalized["tables"] if table.get("has_semantic_color")]
        self.assertEqual(len(colored_tables), 1)
        self.assertEqual(colored_tables[0].get("section"), "통합관리자 권한")
        self.assertIn("blue_bg", set(colored_tables[0].get("palette", [])))

    def test_empty_source_sections_are_not_reported_as_missing(self) -> None:
        notion_info = analyze_document("## 포인트 사용\n")
        source_sections = [
            {"heading": "포인트 사용", "blocks": [{"type": "paragraph", "text": "본문"}]},
            {"heading": "true 포인트 사용 false auto top true 1776 4", "blocks": []},
        ]

        missing = ordered_missing_headings(source_sections, notion_info)

        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
