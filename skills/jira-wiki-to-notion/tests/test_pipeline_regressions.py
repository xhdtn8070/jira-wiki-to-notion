from __future__ import annotations

import sys
import unittest
from pathlib import Path


SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from link_utils import extract_document_links, sanitize_extracted_url  # noqa: E402
from normalize_confluence_page import parse_storage_body  # noqa: E402
from diagram_utils import asset_key  # noqa: E402
from validate_existing import (  # noqa: E402
    analyze_document,
    build_manual_followups,
    build_source_fidelity_findings,
    ordered_missing_headings,
)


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

BROKEN_SPLIT_LINK_STORAGE = """
<table class="wrapped relative-table">
  <tbody>
    <tr>
      <td>
        <p><span class="nolink"><a href="https://order-display.dev.jobkorea.co.kr">https://order-display.dev.jobkorea.co.kr</a></span></p>
        <span class="nolink"><a href="https://order-">https://order-</a></span>
        <span><a href="http://display.dev.albamon.com">display.dev.albamon.com</a></span>
      </td>
    </tr>
  </tbody>
</table>
""".strip()

IMAGE_ONLY_DIAGRAM_SECTION = """
<details>
<summary>Editable Diagram Sources</summary>
- image2025-2-20_15-4-12.png: image-only
</details>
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

    def test_sanitize_extracted_url_rejects_split_host_fragments(self) -> None:
        self.assertEqual(sanitize_extracted_url("https://order-"), "")

    def test_normalize_ignores_broken_split_link_fragments(self) -> None:
        normalized = parse_storage_body(BROKEN_SPLIT_LINK_STORAGE)

        hrefs = {item["href"] for item in normalized["links"]}
        self.assertIn("https://order-display.dev.jobkorea.co.kr", hrefs)
        self.assertIn("http://display.dev.albamon.com", hrefs)
        self.assertNotIn("https://order-", hrefs)

    def test_document_link_extraction_ignores_invalid_split_hosts(self) -> None:
        links = extract_document_links(
            "[broken](https://order-) [valid](https://order-display.dev.jobkorea.co.kr)"
        )

        self.assertIn("https://order-display.dev.jobkorea.co.kr", links)
        self.assertNotIn("https://order-", links)

    def test_image_only_diagram_section_clears_manual_followup_for_missing_images(self) -> None:
        normalized_source = {
            "summary": "",
            "sections": [],
            "tables": [],
            "links": [],
            "attachment_refs": [],
            "image_candidates": [{"filename": "image2025-2-20_15-4-12.png"}],
        }
        notion_info = analyze_document(IMAGE_ONLY_DIAGRAM_SECTION)

        followups = build_manual_followups(normalized_source, notion_info, [], [])

        self.assertEqual(followups, [])

    def test_missing_images_without_diagram_section_still_require_followup(self) -> None:
        normalized_source = {
            "summary": "",
            "sections": [],
            "tables": [],
            "links": [],
            "attachment_refs": [],
            "image_candidates": [{"filename": "image2025-2-20_15-4-12.png"}],
        }
        notion_info = analyze_document("# Dummy\n")

        followups = build_manual_followups(normalized_source, notion_info, [], [])

        self.assertIn(
            "Confirm whether source visuals should be re-added as images or retained as manual follow-up callouts.",
            followups,
        )

    def test_asset_key_normalizes_composed_and_decomposed_unicode(self) -> None:
        composed = "구)CPC API 통합.drawio"
        decomposed = "구)CPC API 통합.drawio"

        self.assertEqual(asset_key(composed), asset_key(decomposed))


if __name__ == "__main__":
    unittest.main()
