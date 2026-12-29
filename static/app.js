// 本地工作台前端：原生 JS，无构建步骤。所有数据走本机 /api。
const $ = (s) => document.querySelector(s);
let currentExam = null, questions = [], papers = [], reviewing = null;
const STATUS = { pending: "待评", graded: "已定稿（AI 定稿）", needs_review: "待复核（分差超阈值）",
                 finalized: "已定稿（教师终评）", blank: "疑似空白", error: "异常可重试" };

async function api(path, opts = {}) {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}
const qLabel = (n) => /^\d+$/.test(String(n)) ? `第${n}题` : String(n);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

async function loadStatus() {
  const s = await api("/api/config/status");
  const modeText = s.grade_mode === "five" ? "五人格去极值模式" : "双评模式";
  $("#keyStatus").textContent = s.has_key
    ? (s.grade_mode === "five"
        ? `模型已配置：${s.model}（单模型五人格）· ${modeText}`
        : `模型已配置：A=${s.model_a} · B=${s.model_b} · ${modeText}`)
    : `未配置模型 Key —— 可先点 Demo 看全流程；真实阅卷请按 README 填 .env · ${modeText}`;
}

async function loadExams() {
  const exams = await api("/api/exams");
  $("#examList").innerHTML = exams.map((e) => `
    <li class="${currentExam === e.id ? "active" : ""}">
      <b>${esc(e.title)}</b><span class="tag">${esc(e.subject || "未填科目")}</span>
      <span>满分 ${e.total_score} · 阈值 ${e.threshold} · 答卷 ${e.paper_count} 份</span>
      ${e.review_count ? `<span class="tag needs_review">待复核 ${e.review_count}</span>` : ""}
      <span style="flex:1"></span>
      <button onclick="openExam(${e.id}, '${esc(e.title).replace(/'/g, "")}')">打开</button>
      <button onclick="copyExam(${e.id})">复制</button>
      <button onclick="editExam(${e.id})">编辑</button>
      <button onclick="delExam(${e.id})">删除</button>
    </li>`).join("") || "<li class='hint'>还没有考试，点 Demo 或新建一个。</li>";
}

window.openExam = async (id, title) => {
  currentExam = id;
  $("#detailCard").hidden = false;
  $("#detailTitle").textContent = title;
  $("#exportLink").href = `/api/exams/${id}/export.csv`;
  await refreshDetail(); await loadExams();
};
window.copyExam = async (id) => { await api(`/api/exams/${id}/copy`, { method: "POST", body: "{}" }); loadExams(); };
window.delExam = async (id) => { if (confirm("删除这场考试及其题目、答卷记录？")) { await api(`/api/exams/${id}`, { method: "DELETE" }); if (currentExam === id) $("#detailCard").hidden = true; loadExams(); } };
window.editExam = async (id) => {
  const title = prompt("考试标题"); if (!title) return;
  const subject = prompt("科目", "") ?? "";
  const total = prompt("满分", "100") ?? "100";
  const threshold = prompt("分差阈值（超过进待复核）", "2") ?? "2";
  await api(`/api/exams/${id}`, { method: "PUT", body: JSON.stringify({ title, subject, total_score: +total, threshold: +threshold }) });
  loadExams();
};

async function refreshDetail() {
  if (!currentExam) return;
  questions = await api(`/api/exams/${currentExam}/questions`);
  papers = await api(`/api/exams/${currentExam}/papers`);
  $("#questionList").innerHTML = questions.map((q) => `
    <li><b>${esc(qLabel(q.number))}</b> ${esc(q.title)} <span class="tag">满分 ${q.max_score}</span>
    <span class="reason">采分点：${esc(q.scoring_points)}</span><span style="flex:1"></span>
    <button onclick="delQuestion(${q.id})">删除</button></li>`).join("") || "<li class='hint'>先添加题目与采分点。</li>";
  $("#paperList").innerHTML = papers.map(paperHtml).join("") || "<p class='hint'>还没有答卷。</p>";
  renderStats(await api(`/api/exams/${currentExam}/stats`));
}
window.delQuestion = async (id) => { await api(`/api/questions/${id}`, { method: "DELETE" }); refreshDetail(); };

function detailText(d) {
  if (!d) return "—";
  if (d.blank) return "判定空白卷";
  return d.items.map((i) => `${esc(qLabel(i.number))} ${i.score}分 <span class="reason">${esc(i.reason)}</span>`).join("；");
}
function fiveHtml(p) {
  const f = p.detail_five;
  if (!f || !f.personas || !f.personas.length) return "";
  const rows = f.personas.map((e) =>
    `<div>${esc(e.persona)}：<b>${e.total}</b>${e.dropped ? ' <span class="tag needs_review">极值去掉</span>' : ""}` +
    ` <span class="reason">${e.detail && e.detail.items ? e.detail.items.map((i) => `${esc(i.number)} ${i.score}`).join(" · ") : "空白"}</span>` +
    `${e.detail && e.detail.items && e.detail.items[0] && e.detail.items[0].reason ? `<div class="reason" style="margin-left:1em">${esc(e.detail.items[0].reason)}</div>` : ""}</div>`).join("");
  return `<div>五人格评分（极差 ${f.range ?? "—"}）：${rows}` +
    `<div>去极值均分：<b>${f.trimmed_mean ?? "—"}</b></div></div>`;
}
function paperHtml(p) {
  return `<div class="paper">
    <img src="/uploads/${esc(p.image_path)}" onclick="window.open(this.src)" alt="答卷">
    <div class="meta">
      <b>${esc(p.anon_code)}</b> <span class="tag ${p.status}">${STATUS[p.status] || p.status}</span>
      <input value="${esc(p.student_name)}" placeholder="学生姓名（可选）" onchange="renamePaper(${p.id}, this.value)" style="width:130px">
      ${p.detail_five ? fiveHtml(p) : `<div>模型A：<b>${p.score_a ?? "—"}</b>（${detailText(p.detail_a)}）</div>
      <div>模型B：<b>${p.score_b ?? "—"}</b>（${detailText(p.detail_b)}）</div>`}
      <div>最终分：<b>${p.final_score ?? "待定"}</b>${p.error ? ` <span class="reason">⚠ ${esc(p.error)}</span>` : ""}</div>
      <div class="row">
        ${p.status === "needs_review" || p.status === "graded" ? `<button class="primary" onclick="openReview(${p.id})">教师终评</button>` : ""}
        ${p.status === "pending" || p.status === "error" ? `<button onclick="gradeOne(${p.id})">${p.status === "error" ? "重试评分" : "评分"}</button>` : ""}
        <button onclick="delPaper(${p.id})">删除</button>
      </div>
    </div></div>`;
}
window.renamePaper = async (id, name) => api(`/api/papers/${id}`, { method: "PUT", body: JSON.stringify({ student_name: name }) });
window.delPaper = async (id) => { if (confirm("删除这份答卷记录？")) { await api(`/api/papers/${id}`, { method: "DELETE" }); refreshDetail(); } };
window.gradeOne = async (id) => { await api(`/api/papers/${id}/grade`, { method: "POST", body: "{}" }); refreshDetail(); loadExams(); };

window.openReview = (id) => {
  reviewing = papers.find((p) => p.id === id);
  $("#reviewImg").src = "/uploads/" + reviewing.image_path;
  $("#reviewAB").innerHTML = `<p>匿名编号 <b>${esc(reviewing.anon_code)}</b> ${esc(reviewing.student_name)}</p>` +
    (reviewing.detail_five ? fiveHtml(reviewing) :
     `<p>模型A ${reviewing.score_a ?? "—"}：${detailText(reviewing.detail_a)}</p>
      <p>模型B ${reviewing.score_b ?? "—"}：${detailText(reviewing.detail_b)}</p>`);
  $("#finalForm").innerHTML = questions.map((q) => {
    const a = (reviewing.detail_a?.items || []).find((i) => String(i.number) === String(q.number));
    const b = (reviewing.detail_b?.items || []).find((i) => String(i.number) === String(q.number));
    const guess = a && b ? Math.round(((+a.score + +b.score) / 2) * 2) / 2 : (a?.score ?? "");
    return `<label>${esc(qLabel(q.number))}终评分（满分 ${q.max_score}）
      <input type="number" step="0.5" min="0" max="${q.max_score}" data-number="${esc(q.number)}" value="${guess}"></label>`;
  }).join("");
  $("#reviewModal").hidden = false;
};
$("#reviewClose").onclick = () => { $("#reviewModal").hidden = true; };
$("#finalSubmit").onclick = async () => {
  const items = [...document.querySelectorAll("#finalForm input")].map((i) => ({ number: i.dataset.number, score: +i.value || 0 }));
  await api(`/api/papers/${reviewing.id}/finalize`, { method: "POST", body: JSON.stringify({ items }) });
  $("#reviewModal").hidden = true; refreshDetail(); loadExams();
};

function renderStats(s) {
  const maxCount = Math.max(1, ...s.distribution.map((d) => d.count));
  $("#statsBox").innerHTML = `
    <div class="stat-cards">
      <div class="stat-card"><b>${s.total_papers}</b>答卷总数</div>
      <div class="stat-card"><b>${s.needs_review}</b>待复核</div>
      <div class="stat-card"><b>${s.finalized}</b>已定稿</div>
      <div class="stat-card"><b>${s.blank}</b>空白卷</div>
      <div class="stat-card"><b>${s.avg_total ?? "—"}</b>平均总分</div>
    </div>
    <h4>每小题平均分 / 得分率</h4>
    ${s.per_question.map((q) => `<div class="bar-row"><span class="bar-label">${esc(qLabel(q.number))}</span>
      <div class="bar-track"><div class="bar-fill" style="width:${q.rate ? q.rate * 100 : 0}%"></div></div>
      <span>${q.avg ?? "—"} / ${q.max_score}（得分率 ${q.rate != null ? Math.round(q.rate * 100) + "%" : "—"}，n=${q.count}）</span></div>`).join("")}
    <h4>总分分布</h4>
    ${s.distribution.map((d) => `<div class="bar-row"><span class="bar-label">${d.range_start} 分段</span>
      <div class="bar-track"><div class="bar-fill" style="width:${d.count / maxCount * 100}%"></div></div>
      <span>${d.count} 人</span></div>`).join("") || "<p class='hint'>暂无已定稿分数。</p>"}`;
}

$("#demoBtn").onclick = async () => {
  const { exam_id } = await api("/api/demo/load", { method: "POST", body: JSON.stringify({ mode: "dual" }) });
  await loadExams(); openExam(exam_id, "【Demo】示例考试·历史材料题");
};
$("#demoFiveBtn").onclick = async () => {
  const { exam_id } = await api("/api/demo/load", { method: "POST", body: JSON.stringify({ mode: "five" }) });
  await loadExams(); openExam(exam_id, "【Demo·五人格】示例考试·高考作文");
};
$("#presetBtn").onclick = async () => {
  const r = await api("/api/presets/gaokao-composition", { method: "POST", body: "{}" });
  const hint = $("#presetHint");
  hint.hidden = false;
  hint.textContent = r.grade_mode === "five"
    ? "高考作文预设已建好（语文 · 满分 60 · 阈值 6 · 内容/表达/发展各 20）。当前是五人格模式，上传作文图片后点「开始评分」即可五人格去极值打分。"
    : "高考作文预设已建好（语文 · 满分 60 · 阈值 6 · 内容/表达/发展各 20）。注意：当前是双评模式，作文推荐五人格——在 .env 里设 GRADE_MODE=five 并配一套 MODEL_* 后重启服务，再回来评分。";
  await loadExams(); openExam(r.exam_id, "高考作文·五人格评分");
};
$("#examForm").onsubmit = async (e) => {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target));
  f.total_score = +f.total_score; f.threshold = +f.threshold;
  const { id } = await api("/api/exams", { method: "POST", body: JSON.stringify(f) });
  e.target.reset(); await loadExams(); openExam(id, f.title);
};
$("#questionForm").onsubmit = async (e) => {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target));
  f.max_score = +f.max_score; f.sort = questions.length;
  await api(`/api/exams/${currentExam}/questions`, { method: "POST", body: JSON.stringify(f) });
  e.target.reset(); refreshDetail();
};
$("#uploadBtn").onclick = async () => {
  const files = [...$("#paperFiles").files];
  if (!files.length) return alert("先选答卷图片（可多选）");
  const payload = [];
  for (const file of files) {
    const data = await new Promise((res) => { const r = new FileReader(); r.onload = () => res(r.result); r.readAsDataURL(file); });
    payload.push({ filename: file.name, data });
  }
  await api(`/api/exams/${currentExam}/papers`, { method: "POST", body: JSON.stringify({ files: payload }) });
  $("#paperFiles").value = ""; refreshDetail();
};
$("#gradeAllBtn").onclick = async (e) => {
  e.target.disabled = true; e.target.textContent = "评分中…（逐份调用模型，请稍候）";
  try { await api(`/api/exams/${currentExam}/grade_all`, { method: "POST", body: "{}" }); }
  finally { e.target.disabled = false; e.target.textContent = "开始评分（待评/异常）"; refreshDetail(); loadExams(); }
};

loadStatus();
(async () => {
  await loadExams();
  // 深链：?exam=<id> 直接打开考试，&review=<paper_id> 直接打开教师终评弹窗
  const q = new URLSearchParams(location.search);
  const examId = +q.get("exam");
  if (examId) {
    const exams = await api("/api/exams");
    const e = exams.find((x) => x.id === examId);
    if (e) {
      await openExam(e.id, e.title);
      const reviewId = +q.get("review");
      if (reviewId && papers.some((p) => p.id === reviewId)) openReview(reviewId);
      if (q.get("view") === "stats") window.scrollTo(0, $("#statsBox").getBoundingClientRect().top + window.scrollY - 80);
      if (q.get("view") === "papers") window.scrollTo(0, $("#paperList").getBoundingClientRect().top + window.scrollY - 80);
    }
  }
})();
