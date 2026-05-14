# 납품일정 두레이 매칭 시스템

납품일정 이미지를 업로드하면 Claude Vision AI로 내용을 추출하고, 두레이 업무와 자동 매칭합니다.
매칭된 업무는 **납품 완료** 버튼 한 번으로 두레이 상태 변경 + 댓글 자동 작성이 됩니다.

## 동작 흐름

```
이미지 업로드
    ↓
Claude Vision API → 납품일정 항목 추출 (기관, 담당자, 내용, 시간 등)
    ↓
두레이 API → 해당 날짜 업무 목록 조회
    ↓
Claude AI → 이미지 항목 ↔ 두레이 업무 매칭 (연관도 점수 포함)
    ↓
웹 화면에 매칭 결과 표시 + [납품 완료] 버튼
    ↓
버튼 클릭 → 담당자 이름 입력
    ↓
두레이 API:
  1. 업무 상태 → "납품 완료" (done 워크플로우)
  2. 댓글 → "납품 완료되었습니다. 담당자: {이름}"
```

## 설치 및 실행

### 1. 환경 변수 설정

```bash
cd backend
cp .env.example .env
# .env 파일을 편집하여 API 키 등 입력
```

### 2. 패키지 설치

```bash
cd backend
pip install -r requirements.txt
```

### 3. 서버 실행

```bash
cd backend
python main.py
```

브라우저에서 `http://localhost:8000` 접속

## 환경 변수 설명

| 변수 | 설명 |
|------|------|
| `ANTHROPIC_API_KEY` | Claude API 키 (이미지 OCR + AI 매칭) |
| `DOORAY_API_KEY` | 두레이 API 토큰 (두레이 설정 > 개인설정 > API 토큰) |
| `DOORAY_TENANT` | 두레이 테넌트 도메인 (예: `mycompany.dooray.com`) |
| `DOORAY_PROJECT_IDS` | 조회할 프로젝트 ID 목록, 쉼표 구분 |
| `DOORAY_DELIVERY_WORKFLOW_ID` | 납품완료 워크플로우 ID (없으면 기본 done 사용) |

## 두레이 API 키 발급

1. 두레이 접속 → 우측 상단 프로필 클릭
2. **개인설정** → **API 토큰** 탭
3. 토큰 생성 후 `.env`의 `DOORAY_API_KEY`에 입력

## 두레이 프로젝트 ID 확인

두레이 프로젝트 URL: `https://mycompany.dooray.com/project/{projectId}/tasks`
URL의 `{projectId}` 부분을 `DOORAY_PROJECT_IDS`에 입력
