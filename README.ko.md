# jira-wiki-to-notion

Jira/Confluence 위키 페이지를 Notion 문서로 정리하고, 이미 옮겨진 결과를 다시 검증할 수 있게 해주는 공개 Codex 스킬입니다.

영문 원본: [README.md](./README.md)

## 무엇을 할 수 있나

- Jira/Confluence 원문을 기준으로 기존 Notion 페이지를 수정
- Jira/Confluence 원문을 기준으로 새 Notion 페이지를 생성
- 현재 Notion 페이지가 원문과 현재 스킬 규칙에 맞는지 검증
- before/after 비교와 재실행을 위한 evidence bundle 생성

## 최소 입력값

- `JIRA_PAT`
- `source_jira_url`
- `target_notion_url`

## 동작 모드

- `repair_existing`
- `create_from_source`
- `validate_existing`

## 최근 validation 개선

- 같은 제목의 헤딩이 여러 번 반복되는 문서는 occurrence 순서대로 비교해서, 정상 문서가 잘못된 순서 경고를 받지 않도록 했습니다.
- Markdown 링크 안의 URL에 괄호가 들어가도 끝까지 추출하도록 보완해서, 긴 Swagger, SharePoint, sequence diagram 링크가 validation 중간에 잘리지 않게 했습니다.

## Codex에 설치하기

기본적으로는 Git 기반 설치 경로를 사용하세요.

```bash
python ~/.codex/skills/.system/skill-installer/scripts/install-skill-from-github.py \
  --repo xhdtn8070/jira-wiki-to-notion \
  --path skills/jira-wiki-to-notion \
  --method git
```

설치 후에는 Codex를 다시 시작해야 새 스킬이 인식됩니다.

Fork 같은 GUI Git 클라이언트를 사용해도 이 설치 흐름에는 문제가 없습니다. 공개 GitHub 저장소 루트에 `README.md`가 있고, 저장소 안에 `skills/jira-wiki-to-notion/` 경로만 유지되면 installer가 그대로 사용할 수 있습니다.

대안 설치 명령:

```bash
python ~/.codex/skills/.system/skill-installer/scripts/install-skill-from-github.py \
  --url https://github.com/xhdtn8070/jira-wiki-to-notion/tree/main/skills/jira-wiki-to-notion \
  --method git
```

## 문제 해결

- `CERTIFICATE_VERIFY_FAILED` 오류가 보이면 `--method git`를 사용하세요.
- public repo 설치에는 `GITHUB_TOKEN`이나 `GH_TOKEN`이 필요하지 않습니다.
- 설치 후 Codex를 다시 시작해야 새 스킬이 잡힙니다.
- installer가 계속 실패하면 아래 수동 설치 방법을 사용하세요.

## 수동 설치

```bash
git clone https://github.com/xhdtn8070/jira-wiki-to-notion.git
cp -R jira-wiki-to-notion/skills/jira-wiki-to-notion "${CODEX_HOME:-$HOME/.codex}/skills/"
```

## 저장소 구조

```text
README.md
README.ko.md
skills/
  jira-wiki-to-notion/
```

## Private Overlay

조직별 page mapping, 내부 기본값, 실제 운영 사례집은 이 public repo 밖에서 따로 관리하세요.
