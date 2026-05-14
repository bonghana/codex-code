import base64
import json
import os
import re
from datetime import datetime
from typing import Optional

import anthropic
import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

load_dotenv()

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
DOORAY_API_KEY = os.getenv("DOORAY_API_KEY", "")
DOORAY_TENANT = os.getenv("DOORAY_TENANT", "")
DOORAY_PROJECT_IDS = [p.strip() for p in os.getenv("DOORAY_PROJECT_IDS", "").split(",") if p.strip()]
DOORAY_DELIVERY_WORKFLOW_ID = os.getenv("DOORAY_DELIVERY_WORKFLOW_ID", "")
DOORAY_BASE_URL = f"https://{DOORAY_TENANT}" if DOORAY_TENANT else "https://api.dooray.com"

anthropic_client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY) if ANTHROPIC_API_KEY else None

app = FastAPI(title="납품일정 두레이 매칭 시스템")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

DOORAY_HEADERS = {
    "Authorization": f"dooray-api {DOORAY_API_KEY}",
    "Content-Type": "application/json",
}


# ──────────────────────────────────────────────
# 이미지에서 납품일정 추출
# ──────────────────────────────────────────────
@app.post("/api/extract-tasks")
async def extract_tasks(file: UploadFile = File(...)):
    if not anthropic_client:
        raise HTTPException(status_code=500, detail="ANTHROPIC_API_KEY가 설정되지 않았습니다.")

    image_bytes = await file.read()
    image_b64 = base64.standard_b64encode(image_bytes).decode()
    media_type = file.content_type or "image/png"

    response = anthropic_client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=4096,
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {"type": "base64", "media_type": media_type, "data": image_b64},
                    },
                    {
                        "type": "text",
                        "text": (
                            "이 이미지는 납품일정 관리 표입니다. 모든 행을 읽어서 JSON으로 반환하세요.\n\n"
                            "각 행에서 추출할 필드:\n"
                            "- row_type: 행 유형 (납품일정, 미팅, 흘지로픽업 등)\n"
                            "- title: 전체 내용 텍스트\n"
                            "- organization: 기관/고객사명 (대괄호 안의 내용, 예: KIAT, KISTEP)\n"
                            "- person_name: 대상자/담당 이름 (예: 김나혜선임, 이건호연구원)\n"
                            "- detail: 상세 내용 (납품 물품, 장소, 수량 등)\n"
                            "- time_info: 시간 정보 (예: 오전9시, 오전10시반)\n"
                            "- location: 장소\n"
                            "- assignee: 오른쪽 끝 담당 영업직원 이름\n"
                            "- requires_confirmation: 확인필요 여부 (true/false)\n"
                            "- is_urgent: 금일화물발송 등 긴급 여부 (true/false)\n\n"
                            "이미지 하단에 날짜가 있으면 extracted_date 필드로 포함하세요.\n"
                            '반드시 {"extracted_date": "YYYY-MM-DD", "tasks": [...]} 형식의 유효한 JSON만 반환하세요.'
                        ),
                    },
                ],
            }
        ],
    )

    raw_text = response.content[0].text
    json_match = re.search(r"\{.*\}", raw_text, re.DOTALL)
    try:
        return json.loads(json_match.group() if json_match else raw_text)
    except json.JSONDecodeError:
        return {"extracted_date": None, "tasks": [], "raw": raw_text}


# ──────────────────────────────────────────────
# 두레이 업무 조회
# ──────────────────────────────────────────────
@app.get("/api/dooray/tasks")
async def get_dooray_tasks(target_date: Optional[str] = None):
    if not DOORAY_API_KEY or not DOORAY_PROJECT_IDS:
        return {
            "tasks": [],
            "warning": "DOORAY_API_KEY 또는 DOORAY_PROJECT_IDS가 설정되지 않았습니다.",
        }

    if target_date is None:
        target_date = datetime.today().strftime("%Y-%m-%d")

    all_tasks: list = []
    async with httpx.AsyncClient(timeout=15) as client:
        for project_id in DOORAY_PROJECT_IDS:
            try:
                resp = await client.get(
                    f"{DOORAY_BASE_URL}/task/v1/projects/{project_id}/tasks",
                    headers=DOORAY_HEADERS,
                    params={"dueDate": target_date, "size": 200, "page": 0},
                )
                if resp.status_code == 200:
                    for task in resp.json().get("result", []):
                        task["_projectId"] = project_id
                        all_tasks.append(task)
            except Exception as e:
                print(f"두레이 프로젝트 {project_id} 조회 오류: {e}")

    return {"tasks": all_tasks, "date": target_date}


# ──────────────────────────────────────────────
# 이미지 업무 ↔ 두레이 업무 매칭
# ──────────────────────────────────────────────
@app.post("/api/match-tasks")
async def match_tasks(data: dict):
    if not anthropic_client:
        raise HTTPException(status_code=500, detail="ANTHROPIC_API_KEY가 설정되지 않았습니다.")

    image_tasks: list = data.get("imageTasks", [])
    dooray_tasks: list = data.get("doorayTasks", [])

    if not image_tasks:
        return {"matches": []}

    # 두레이 업무가 없으면 이미지 업무만 반환 (매칭 없음)
    if not dooray_tasks:
        return {
            "matches": [
                {
                    "imageTask": t,
                    "doorayTaskId": None,
                    "doorayProjectId": None,
                    "dooraySubject": None,
                    "confidence": 0,
                    "reason": "두레이 업무 없음",
                }
                for t in image_tasks
            ]
        }

    dooray_summary = [
        {
            "id": t.get("id"),
            "projectId": t.get("_projectId"),
            "subject": t.get("subject", ""),
            "users": [u.get("member", {}).get("name", "") for u in t.get("users", []) if u.get("type") == "to"],
        }
        for t in dooray_tasks
    ]

    prompt = f"""아래 이미지 납품일정 목록과 두레이 업무 목록을 매칭해주세요.

[이미지 납품일정]
{json.dumps(image_tasks, ensure_ascii=False, indent=2)}

[두레이 업무]
{json.dumps(dooray_summary, ensure_ascii=False, indent=2)}

매칭 기준 (우선순위 순):
1. 기관명/고객사명 일치 (organization 필드)
2. 담당자 이름 포함 여부
3. 납품 내용 키워드 유사도
4. 담당 영업직원(assignee) 일치

각 이미지 업무를 두레이 업무 중 가장 연관성 높은 것에 매칭하세요.
연관성이 없으면 doorayTaskId를 null로 설정하세요.

반드시 아래 JSON 형식만 반환하세요:
{{
  "matches": [
    {{
      "imageTask": {{원본 이미지 업무 객체}},
      "doorayTaskId": "두레이 업무 ID 또는 null",
      "doorayProjectId": "프로젝트 ID 또는 null",
      "dooraySubject": "두레이 업무 제목 또는 null",
      "confidence": 0~100,
      "reason": "매칭 이유 한 줄"
    }}
  ]
}}"""

    response = anthropic_client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=4096,
        messages=[{"role": "user", "content": prompt}],
    )

    raw = response.content[0].text
    json_match = re.search(r"\{.*\}", raw, re.DOTALL)
    try:
        return json.loads(json_match.group() if json_match else raw)
    except json.JSONDecodeError:
        return {"matches": [], "raw": raw}


# ──────────────────────────────────────────────
# 납품 완료 처리
# ──────────────────────────────────────────────
@app.post("/api/dooray/complete-delivery")
async def complete_delivery(data: dict):
    task_id: str = data.get("taskId", "")
    project_id: str = data.get("projectId", "")
    assignee_name: str = data.get("assigneeName", "담당자")

    if not task_id or not project_id:
        raise HTTPException(status_code=400, detail="taskId와 projectId가 필요합니다.")
    if not DOORAY_API_KEY:
        raise HTTPException(status_code=500, detail="DOORAY_API_KEY가 설정되지 않았습니다.")

    results: dict = {}
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

    async with httpx.AsyncClient(timeout=15) as client:
        # 1. 워크플로우 상태를 납품완료로 변경
        workflow_payload: dict = {"workflowClass": "done"}
        if DOORAY_DELIVERY_WORKFLOW_ID:
            workflow_payload["workflowId"] = DOORAY_DELIVERY_WORKFLOW_ID

        status_resp = await client.post(
            f"{DOORAY_BASE_URL}/task/v1/projects/{project_id}/tasks/{task_id}/set-workflow",
            headers=DOORAY_HEADERS,
            json=workflow_payload,
        )
        results["statusUpdate"] = {
            "success": status_resp.status_code in (200, 201, 204),
            "httpStatus": status_resp.status_code,
        }

        # 2. 납품완료 댓글 작성
        comment_body = f"납품 완료되었습니다.\n\n담당자: **{assignee_name}**\n완료 시각: {now_str}"
        comment_resp = await client.post(
            f"{DOORAY_BASE_URL}/task/v1/projects/{project_id}/tasks/{task_id}/logs",
            headers=DOORAY_HEADERS,
            json={"content": comment_body, "type": "comment"},
        )
        results["comment"] = {
            "success": comment_resp.status_code in (200, 201),
            "httpStatus": comment_resp.status_code,
        }

    return {
        "success": results["statusUpdate"]["success"] and results["comment"]["success"],
        "taskId": task_id,
        "assigneeName": assignee_name,
        "completedAt": now_str,
        "details": results,
    }


# ──────────────────────────────────────────────
# 정적 파일 서빙 (프론트엔드)
# ──────────────────────────────────────────────
frontend_dir = os.path.join(os.path.dirname(__file__), "..", "frontend")
if os.path.isdir(frontend_dir):
    app.mount("/static", StaticFiles(directory=frontend_dir), name="static")

    @app.get("/")
    async def serve_frontend():
        return FileResponse(os.path.join(frontend_dir, "index.html"))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
