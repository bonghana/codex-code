const API = "";  // 같은 서버면 빈 문자열, 별도 서버면 "http://localhost:8000"

// ─────────────────────────── 상태 ───────────────────────────
let currentMatches = [];   // [{imageTask, doorayTaskId, doorayProjectId, dooraySubject, confidence, reason}]
let pendingCompleteIdx = null;

// ─────────────────────────── 초기화 ───────────────────────────
document.addEventListener("DOMContentLoaded", () => {
  const today = new Date().toISOString().split("T")[0];
  document.getElementById("targetDate").value = today;

  setupUploadArea();
  document.getElementById("btnAnalyze").addEventListener("click", runAnalysis);
});

function setupUploadArea() {
  const area = document.getElementById("uploadArea");
  const input = document.getElementById("fileInput");

  area.addEventListener("click", () => input.click());
  area.addEventListener("dragover", (e) => { e.preventDefault(); area.classList.add("dragover"); });
  area.addEventListener("dragleave", () => area.classList.remove("dragover"));
  area.addEventListener("drop", (e) => {
    e.preventDefault();
    area.classList.remove("dragover");
    handleFile(e.dataTransfer.files[0]);
  });
  input.addEventListener("change", () => handleFile(input.files[0]));
}

function handleFile(file) {
  if (!file) return;
  const reader = new FileReader();
  reader.onload = (e) => {
    const img = document.getElementById("previewImg");
    img.src = e.target.result;
    img.classList.remove("hidden");
  };
  reader.readAsDataURL(file);
  document.getElementById("btnAnalyze").disabled = false;
}

// ─────────────────────────── 분석 흐름 ───────────────────────────
async function runAnalysis() {
  const file = document.getElementById("fileInput").files[0];
  if (!file) return alert("이미지를 먼저 업로드하세요.");

  const targetDate = document.getElementById("targetDate").value;

  showProgress(10, "이미지에서 납품일정 추출 중...");
  document.getElementById("resultSection").classList.add("hidden");

  try {
    // Step 1: 이미지 OCR
    const imageTasks = await extractTasks(file);
    showProgress(40, `이미지에서 ${imageTasks.length}건 추출 완료. 두레이 업무 조회 중...`);

    // Step 2: 두레이 업무 조회
    const doorayTasks = await fetchDoorayTasks(targetDate);
    showProgress(65, `두레이 ${doorayTasks.length}건 조회 완료. AI 매칭 중...`);

    // Step 3: 매칭
    const matches = await matchTasks(imageTasks, doorayTasks);
    showProgress(100, "매칭 완료!");

    currentMatches = matches;
    renderResults(matches);

    setTimeout(() => document.getElementById("progressArea").classList.add("hidden"), 800);
  } catch (err) {
    showProgress(0, "오류: " + err.message);
    console.error(err);
  }
}

// ─────────────────────────── API 호출 ───────────────────────────
async function extractTasks(file) {
  const form = new FormData();
  form.append("file", file);
  const resp = await fetch(`${API}/api/extract-tasks`, { method: "POST", body: form });
  if (!resp.ok) throw new Error(`이미지 분석 실패 (${resp.status})`);
  const data = await resp.json();

  // 날짜가 이미지에서 추출된 경우 날짜 필드에 반영
  if (data.extracted_date) {
    document.getElementById("targetDate").value = data.extracted_date;
  }
  return data.tasks || [];
}

async function fetchDoorayTasks(date) {
  const resp = await fetch(`${API}/api/dooray/tasks?target_date=${date}`);
  if (!resp.ok) throw new Error(`두레이 조회 실패 (${resp.status})`);
  const data = await resp.json();
  return data.tasks || [];
}

async function matchTasks(imageTasks, doorayTasks) {
  const resp = await fetch(`${API}/api/match-tasks`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ imageTasks, doorayTasks }),
  });
  if (!resp.ok) throw new Error(`매칭 실패 (${resp.status})`);
  const data = await resp.json();
  return data.matches || [];
}

async function callCompleteDelivery(taskId, projectId, assigneeName) {
  const resp = await fetch(`${API}/api/dooray/complete-delivery`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ taskId, projectId, assigneeName }),
  });
  if (!resp.ok) {
    const err = await resp.json().catch(() => ({}));
    throw new Error(err.detail || `납품완료 처리 실패 (${resp.status})`);
  }
  return resp.json();
}

// ─────────────────────────── 렌더링 ───────────────────────────
function renderResults(matches) {
  const section = document.getElementById("resultSection");
  const list = document.getElementById("matchList");
  const countBadge = document.getElementById("resultCount");

  const matched = matches.filter((m) => m.doorayTaskId).length;
  countBadge.textContent = `전체 ${matches.length}건 / 매칭 ${matched}건`;

  list.innerHTML = "";
  matches.forEach((m, idx) => renderMatchCard(m, idx, list));
  section.classList.remove("hidden");
}

function renderMatchCard(m, idx, container) {
  const task = m.imageTask || {};
  const hasMatch = !!m.doorayTaskId;
  const isUrgent = task.is_urgent;
  const isMeeting = (task.row_type || "").includes("미팅");
  const isCompleted = m._completed;

  const typeClass = isUrgent ? "urgent" : isMeeting ? "meeting" : "";
  const cardClass = isCompleted ? "completed" : !hasMatch ? "no-match" : "";

  const confidenceColor =
    m.confidence >= 80 ? "#16a34a" : m.confidence >= 50 ? "#d97706" : "#dc2626";

  const metaParts = [
    task.organization && `기관: ${task.organization}`,
    task.person_name && `대상: ${task.person_name}`,
    task.time_info && `시간: ${task.time_info}`,
    task.location && `장소: ${task.location}`,
    task.assignee && `담당: ${task.assignee}`,
  ].filter(Boolean);

  const dooraySection = hasMatch
    ? `<div class="dooray-match">
        <div class="match-label">🔗 두레이 매칭 업무</div>
        <div class="match-subject">${escHtml(m.dooraySubject || "")}</div>
        <div class="confidence-bar">
          <div class="confidence-fill" style="width:${m.confidence}%;background:${confidenceColor}"></div>
        </div>
        <div class="confidence-reason">${escHtml(m.reason || "")} (${m.confidence}%)</div>
      </div>`
    : `<div class="dooray-match" style="color:#6b7280">매칭된 두레이 업무 없음</div>`;

  let rightContent;
  if (isCompleted) {
    rightContent = `
      <div class="completed-badge">✅ 납품완료</div>
      <div class="assignee-chip">👤 ${escHtml(m._completedBy || "")}</div>`;
  } else if (hasMatch) {
    rightContent = `
      <button class="btn-complete" onclick="openModal(${idx})">
        📦 납품 완료
      </button>`;
  } else {
    rightContent = `<span style="font-size:0.8rem;color:#6b7280">두레이 연동 필요</span>`;
  }

  const card = document.createElement("div");
  card.className = `match-card ${cardClass}`;
  card.id = `card-${idx}`;
  card.innerHTML = `
    <div class="match-left">
      <span class="match-type ${typeClass}">${escHtml(task.row_type || "일정")}</span>
      <div class="image-title">${escHtml(task.title || task.detail || "")}</div>
      <div class="image-meta">${metaParts.map((p) => `<span>${escHtml(p)}</span>`).join("")}</div>
      ${dooraySection}
    </div>
    <div class="match-right">${rightContent}</div>`;
  container.appendChild(card);
}

// ─────────────────────────── 납품완료 모달 ───────────────────────────
function openModal(idx) {
  pendingCompleteIdx = idx;
  const m = currentMatches[idx];
  const task = m.imageTask || {};

  document.getElementById("modalTaskTitle").textContent =
    `${task.title || task.detail || ""}\n두레이: ${m.dooraySubject || ""}`;
  document.getElementById("assigneeInput").value = task.assignee || "";
  document.getElementById("modal").classList.remove("hidden");
  document.getElementById("assigneeInput").focus();
}

function closeModal() {
  document.getElementById("modal").classList.add("hidden");
  pendingCompleteIdx = null;
}

async function confirmComplete() {
  if (pendingCompleteIdx === null) return;

  const idx = pendingCompleteIdx;
  const m = currentMatches[idx];
  const assigneeName = document.getElementById("assigneeInput").value.trim();

  if (!assigneeName) {
    alert("담당 영업자 이름을 입력하세요.");
    return;
  }

  closeModal();

  // 버튼을 로딩 상태로
  const card = document.getElementById(`card-${idx}`);
  if (card) {
    const btn = card.querySelector(".btn-complete");
    if (btn) { btn.disabled = true; btn.textContent = "처리 중..."; }
  }

  try {
    await callCompleteDelivery(m.doorayTaskId, m.doorayProjectId, assigneeName);

    // 성공: 상태 업데이트 후 재렌더
    currentMatches[idx]._completed = true;
    currentMatches[idx]._completedBy = assigneeName;

    const list = document.getElementById("matchList");
    const oldCard = document.getElementById(`card-${idx}`);
    const newCard = document.createElement("div");
    renderMatchCard(currentMatches[idx], idx, { appendChild: (el) => list.replaceChild(el, oldCard) });
  } catch (err) {
    alert("납품완료 처리 실패: " + err.message);
    // 버튼 복구
    if (card) {
      const btn = card.querySelector(".btn-complete");
      if (btn) { btn.disabled = false; btn.textContent = "📦 납품 완료"; }
    }
  }
}

// ─────────────────────────── 유틸 ───────────────────────────
function showProgress(pct, msg) {
  document.getElementById("progressArea").classList.remove("hidden");
  document.getElementById("progressFill").style.width = pct + "%";
  document.getElementById("progressMsg").textContent = msg;
}

function escHtml(str) {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}
