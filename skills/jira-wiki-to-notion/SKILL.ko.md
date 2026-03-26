# Jira Wiki To Notion 스킬 안내서

이 문서는 사람이 읽기 위한 한국어 설명서입니다.  
실행 기준 원문은 [SKILL.md](SKILL.md) 입니다.

## 개요

이 스킬은 Jira/Confluence 원문을 기준으로 Notion 문서를 정리하는 용도입니다.

기본 동작은 페이지 1개 기준이 아니라 subtree 기준입니다.  
즉 source 페이지에 자식/하위 페이지가 있으면, 대응되는 Notion root 아래의 모든 descendant까지 같이 처리하는 것이 기본값입니다.  
사용자가 명시적으로 요청한 경우에만 page-only로 좁혀야 합니다.

세 가지 방식으로 사용할 수 있습니다.

- `repair_existing`
  - 이미 존재하는 Notion 페이지를 원문 기준으로 보정
- `create_from_source`
  - Jira/Confluence 원문을 기준으로 대상 Notion 위치에 새 페이지 생성
- `validate_existing`
  - 기존 Notion 페이지 또는 여러 페이지 묶음을 source와 현재 규칙 기준으로 읽기 전용 재검증

핵심 원칙은 다음과 같습니다.

- 텍스트, 표, 링크, 문서 구조는 원문을 기준으로 복구합니다.
- 가능하면 Notion 네이티브 구조로 재구성합니다.
- 스크린샷은 텍스트나 표로 복원하기 어려운 시각 자료에만 제한적으로 사용합니다.
- source payload와 evidence bundle을 남겨서 나중에 재검증과 재사용이 가능하게 합니다.

## 이 스킬이 하는 일

- `create_from_source` 모드에서 원문 기반 신규 페이지 생성
- 헤딩 정리 및 원문 순서에 맞는 섹션 재구성
- HTML/CSS/import 잔재 제거
- 표를 Notion 네이티브 형태로 정리
- 의미를 가지는 원본 표 배경색은 가장 가까운 Notion 표 셀 색으로 보존
- Confluence `expand` 매크로를 Notion 펼치기(toggle/details)로 복구
- Confluence `ui-tabs` / `ui-tab`을 Notion 탭으로 복구
- draw.io 비교 섹션이 잘못 DB로 바뀐 경우 시각 비교 구조로 복구
- 깨진 링크 복구 및 중요한 링크 유지
- 외부 URL은 원문 목적지를 유지한다. 단, Notion이 `/:x:/` 같은 shortcode 경로를 이모지로 바꾸는 경우에는 `/%3Ax%3A/` 형태로 안전 인코딩한다.
- child page, page mention 등 기존 구조 보존
- source root 아래 descendant 전체를 따라가는 batch 확장
- 원문 출처(provenance) 추가
- 다이어그램, 이미지, 스크린샷 등 시각 자료 보강
- 실행 결과를 evidence bundle로 저장
- 읽기 전용 validation report와 remediation suggestion 생성

## 이 스킬이 기본적으로 하지 않는 일

- 기존 Notion 페이지의 URL 변경
- 기존 Notion 페이지의 제목 변경
- 페이지 hierarchy나 child page 구조 변경
- 원문 의미나 비즈니스 의도 변경
- 필요 이상으로 문체를 크게 바꾸는 전면 rewrite
- draw.io raw 데이터나 XML을 Notion 본문/캡션에 직접 붙여넣는 작업
- `create_from_source` 모드에서 관련 없는 형제 페이지를 건드리는 작업

## 기본 산출물

- 수정되었거나 새로 생성된 Notion 페이지
- evidence bundle
- `change-report.md`
- `manifest.json`
- 재실행/재검증용 source archive
- `validate_existing`용 validation artifact

evidence bundle 기본 경로는 아래와 같습니다.

```text
$CODEX_HOME/skill-runs/jira-wiki-to-notion/<notion-page-id>/<timestamp>/
```

## 실패 시 처리 원칙

- source와 target 해석이 불명확하면 Notion 수정 또는 생성 전에 멈춥니다.
- Jira live 접근이 실패하면 `archived_source` 모드로 전환합니다.
- 이미지 업로드가 실패하면 조용히 넘어가지 않고, 후속 확인이 필요하다는 사실을 남깁니다.
- draw.io raw source를 구하지 못하면 렌더된 이미지는 유지하고, evidence bundle에는 `image-only` 상태로 기록합니다.
- draw.io raw는 확보했지만 Notion 업로드가 실패하면, raw 파일은 bundle에 남기고 validation/manual follow-up으로 추적합니다.
- 탭/펼치기 같은 매크로가 import 과정에서 artifact text로 깨졌다면, 구조를 복구하기 전에는 성공으로 간주하지 않습니다.
- validation 단계에서는 원본의 의미 있는 표 색상 같은 raw marker를 normalized 결과와 교차 확인해서, normalize 누락이 조용히 통과하지 않도록 해야 합니다.
- 탭은 “존재 여부”만으로 통과시키지 않습니다. source 탭 제목 순서가 맞아야 하고, 의미 있는 본문이 있는 탭은 Notion 탭 내부에도 본문이 있어야 하며, `빈 탭입니다` 같은 placeholder는 실패로 봅니다.
- 다이어그램 원본 첨부 파일명 비교는 Unicode 정규화를 적용해서, 한글 파일명이 composed/decomposed 차이만 있을 때 false warning이 생기지 않게 해야 합니다.

## 최소 입력값

공유용 기준의 입력 계약은 아래 3개입니다.

- `JIRA_PAT`
- `source_jira_url`
- `target_notion_url`

이 3개면 첫 실행을 시작할 수 있어야 합니다.

`target_notion_url`의 의미는 모드에 따라 달라집니다.

- `repair_existing`
  - 수정할 기존 Notion 페이지 URL
- `create_from_source`
  - 새 페이지를 생성할 parent page 또는 database/data source URL

source 페이지에 descendant가 있으면 `target_notion_url` 은 대응되는 Notion subtree root로 해석하는 것이 기본값입니다.  
현재 페이지만 처리하려면 사용자가 명시적으로 page-only를 요청해야 합니다.

즉 스킬은 아래를 자동으로 해야 합니다.

- source URL에서 Confluence `pageId`를 추출한다.
- target URL을 읽고 기존 페이지 수정인지 새 페이지 생성인지 해석한다.
- 사용자가 고급 제어를 원할 때만 추가 입력을 받는다.

`validate_existing`에서는 현재 Notion 페이지를 local text dump로 저장한 뒤 validator 스크립트를 실행합니다.
가능하면 archived raw source page JSON과 normalized output을 함께 보관하고 사용해서, normalize 과정에서 표 색상이나 매크로 body가 유실된 경우에도 validator가 이를 감지할 수 있어야 합니다.
탭이 있는 source section은 title만 얹는 식으로 고치면 안 되고, source section 전체를 다시 렌더링해서 탭 내부 본문까지 함께 복구해야 합니다.

## 고급 입력값

- `operation_mode`
  - `repair_existing`
  - `create_from_source`
  - `validate_existing`
- `scope_mode`
  - `subtree`
    - 기본값. 전체 descendant를 재귀적으로 처리
  - `page_only`
    - 사용자가 명시적으로 현재 페이지만 요청한 경우
- `source_mode`
  - `live_jira`
  - `archived_source`
- source page URL 또는 명시적 Confluence page ID
- Confluence base URL
  - source URL이 없을 때만 직접 넘깁니다.
- validation용 saved Notion dump 또는 batch용 dump directory
- evidence mode
  - 기본값: `required`
- diagram mode
  - 기본값: `preserve_image_and_archive_raw`
- diagram delivery mode
  - 기본값: `upload_to_notion`
  - fallback: `archive_only`
- sharing audience
  - 기본값: `general`
- 반복 작업이나 대량 작업을 위한 선택적 page-mapping cache
- batch validation용 JSON manifest

## 표준 실행 흐름

1. `source_jira_url`, `target_notion_url`, `operation_mode`에서 시작합니다.
2. source URL에서 Confluence `pageId`를 추출하거나, 이미 있다면 cached mapping을 재사용합니다.
3. source 페이지에 descendant가 있는지 먼저 확인합니다. 있으면 기본값은 `scope_mode=subtree` 입니다.
4. `repair_existing` 모드라면 현재 Notion root 페이지를 `notion-before.md` 와 before screenshot으로 저장합니다.
5. `create_from_source` 모드라면 대상 Notion 위치를 읽고, parent page인지 database/data source인지 확정합니다.
6. page-only 실행은 `scripts/fetch_confluence_tree.py page`, subtree 실행은 `scripts/fetch_confluence_tree.py tree` 로 source를 확보합니다.
7. subtree 실행이라면 `target_notion_url` 아래 descendant를 수집하고, `scripts/build_subtree_manifest.py` 로 recursive batch manifest를 만듭니다.
8. `scripts/normalize_confluence_page.py` 로 원문을 정규화합니다.
9. `scripts/build_remediation_brief.py` 로 수정 또는 생성 체크리스트를 만듭니다.
10. `repair_existing` 모드라면 기존 Notion 페이지 또는 subtree를 인플레이스로 수정합니다.
11. `create_from_source` 모드라면 대상 위치 아래 새 Notion 페이지 또는 subtree를 생성하고, 기본 제목은 source 제목을 사용합니다.
12. `validate_existing` 모드라면 현재 Notion 페이지 또는 subtree를 local dump로 저장하고 `scripts/validate_existing.py` 를 `page` 또는 `batch` 모드로 실행합니다.
13. repair/create 결과는 `notion-after.md` 와 after screenshot으로 저장합니다.
14. `scripts/create_evidence_bundle.py` 로 evidence bundle을 생성합니다.
15. 필요하면 `scripts/render_case_study.py` 로 공유용 사례 문서를 만듭니다.
16. validation 흐름에서는 `validation-report.md`, `validation-result.json`, `remediation-suggestions.md` 만 남기고 페이지는 수정하지 않습니다.

## 기본 범위 규칙

- source 페이지에 descendant가 있으면 전체 subtree가 기본 범위입니다.
- target Notion 페이지가 허브/root 역할이면 그 아래의 descendant 전체를 매칭하고 처리합니다.
- 사용자가 명시적으로 “이 페이지만”이라고 한 경우에만 page-only로 좁힙니다.
- subtree 실행의 기본 순서는 아래입니다.
  - source tree fetch
  - target descendant index 수집
  - recursive batch manifest 생성
  - repair/create/validate batch 실행

## operation mode

### `repair_existing`

이미 Notion 페이지가 있고, 그것을 원문 기준으로 바로잡아야 할 때 사용합니다.

- 대표 입력 형태
  - `JIRA_PAT`
  - 원본 Jira 페이지 URL 또는 subtree root URL
  - 기존 Notion 페이지 URL 또는 subtree root URL
- 기존 페이지의 identity는 유지하고 본문을 수정합니다.
- source 페이지에 descendant가 있으면 기본적으로 전체 subtree를 수정합니다.

### `create_from_source`

아직 쓸 만한 Notion 페이지가 없고, Jira 원문을 기준으로 새 페이지를 만들어야 할 때 사용합니다.

- 대표 입력 형태
  - `JIRA_PAT`
  - 원본 Jira 페이지 URL 또는 subtree root URL
  - 새 페이지를 만들 Notion parent page 또는 database/data source URL
- 대상 위치 아래 새 페이지를 만든 뒤 source 기준으로 검증합니다.
- source 페이지에 descendant가 있으면, 사용자가 명시적으로 좁히지 않는 한 subtree 전체를 생성합니다.
- 생성이 끝난 뒤에는 필요하면 새 매핑을 공개 코어 밖의 private cache에 기록할 수 있습니다.

### `validate_existing`

이미 존재하는 Notion 페이지를 다시 검증하고 싶을 때 사용합니다.

- 대표 입력 형태
  - `JIRA_PAT`
  - 원본 Jira 페이지 URL
  - 대상 Notion 페이지 URL
- 기본 subtree 입력 형태
  - `JIRA_PAT`
  - 원본 Jira root URL
  - 대상 Notion root URL
- batch 입력 형태
  - `JIRA_PAT`
  - validation manifest JSON
  - `<notion-page-id>.md` 규칙으로 저장된 Notion dump directory
- 이 모드는 읽기 전용입니다.
- 페이지를 수정하지 않고 validation result와 remediation suggestion만 만듭니다.
- source 페이지에 descendant가 있으면, 현재 페이지 1개가 아니라 recursive batch를 기본으로 봅니다.

## page-mapping 정책

[page-mapping.md](references/page-mapping.md) 는 필수가 아닙니다.

- 같은 프로젝트를 반복해서 옮길 때 쓰는 private cache 용도입니다.
- 첫 몇 페이지를 정리한 뒤 대량 확장할 때 유용합니다.
- 하지만 처음 쓰는 사람이 이미 source URL과 target Notion URL을 가지고 있다면 없어도 시작할 수 있어야 합니다.
- 실제 매핑은 공개 코어 밖에 두는 것이 맞습니다.

## 최소 실행 형태

운영자가 보는 입력은 아래처럼 읽혀야 합니다.

```text
JIRA_PAT=<token>
source_jira_url=<원본 위키 URL>
target_notion_url=<수정할 페이지 또는 새 페이지를 만들 위치의 URL>
```

그 이후의 `pageId`, operation mode, evidence mode, archive mode, mapping file 같은 값은 스킬 내부 구현 세부사항으로 취급하는 것이 맞습니다.

## validation 인터페이스

공개 validator 인터페이스는 아래 두 가지입니다.

- `validate_existing page`
- `validate_existing batch`

batch validation은 JSON manifest와 Notion dump directory를 같이 사용합니다.

manifest 최소 필드:

- `source_jira_url`
- `target_notion_url`

선택 필드:

- `label`
- `expected_operation_mode`
- `notes`

## source mode

### `live_jira`

- Jira/Confluence가 아직 살아 있을 때 사용합니다.
- REST로 원문을 직접 가져오고 raw payload를 evidence bundle에 저장합니다.

### `archived_source`

- Jira가 이미 닫혔거나, 같은 작업을 다시 재현해야 할 때 사용합니다.
- 기존 `source-page.json` 을 source of truth로 사용합니다.

## 시각 자료 / 다이어그램 처리 원칙

- 이미 독자가 이해할 수 있는 렌더 이미지가 Notion에 있으면 우선 유지합니다.
- Confluence attachment에서 draw.io raw source나 다른 편집 가능한 원본을 확보할 수 있으면 실제 파일을 다운로드해 evidence bundle에 함께 보존합니다.
- 브라우저 자동화가 가능하면 `Editable Diagram Sources` 토글 섹션 안에 raw 파일을 Notion에도 업로드합니다.
- raw source 전체를 Notion 본문이나 캡션에 그대로 넣지 않습니다.
- 텍스트나 표로 충분히 설명할 수 없는 경우에만 section 단위 screenshot fallback을 사용합니다.

## 같이 봐야 하는 문서

- Confluence REST 규칙: [confluence-rest.md](references/confluence-rest.md)
- Notion 보강 기준: [notion-remediation-rubric.md](references/notion-remediation-rubric.md)
- 변경 분류 기준: [change-taxonomy.md](references/change-taxonomy.md)
- evidence bundle 규격: [evidence-spec.md](references/evidence-spec.md)
- 다이어그램 처리 정책: [diagram-policy.md](references/diagram-policy.md)
- Jira sunset 대응: [sunset-archive-mode.md](references/sunset-archive-mode.md)
- 선택적 페이지 매핑 템플릿: [page-mapping.md](references/page-mapping.md)

## 관련 스크립트

- source fetch: `scripts/fetch_confluence_tree.py`
- source normalize: `scripts/normalize_confluence_page.py`
- remediation brief: `scripts/build_remediation_brief.py`
- validation: `scripts/validate_existing.py`
- evidence bundle 생성: `scripts/create_evidence_bundle.py`
- draw.io raw 다운로드: `scripts/download_diagram_sources.py`
- Notion raw 파일 업로드: `scripts/sync_notion_diagram_sources.py`
- recursive manifest 생성: `scripts/build_subtree_manifest.py`
- case-study 렌더링: `scripts/render_case_study.py`
- validation manifest template: `references/validation-manifest.example.json`
- subtree target index template: `references/subtree-target-index.example.json`

## 사례집

공유용 사례 템플릿은 [case-studies/](case-studies/) 에 있습니다.

공개 코어에서는 synthetic 또는 완전 비식별화된 사례만 유지하는 것이 원칙입니다.
