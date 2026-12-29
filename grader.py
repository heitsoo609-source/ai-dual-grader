"""评分引擎：双评（默认）与五人格去极值两种模式。OpenAI 兼容接口，图片 base64 直送视觉模型，不做 OCR。
解析失败 / 调用异常只标记该答卷为 error，可重试，绝不崩服务。"""
import json, base64, mimetypes, os, re, urllib.request, urllib.error
import config

PROMPT = """你是一名严谨的阅卷老师。请根据参考答案与采分点，对图片中的答卷逐小题评分。
只输出 JSON，不要输出任何其他文字，格式：
{"blank": false, "items": [{"number": "小题号", "score": 分数, "reason": "给分理由，一句话"}], "total": 总分}
规则：每小题分数不得超过该题满分；答非所问或未作答给 0 分并说明；整份答卷空白时 blank 为 true、items 为空、total 为 0。
题目与采分点如下：
{questions}
"""

def _questions_text(questions):
    lines = []
    for q in questions:
        lines.append(f"第{q['number']}题（满分{q['max_score']}）{q.get('title','')}\n"
                     f"参考答案：{q.get('reference_answer','')}\n采分点：{q.get('scoring_points','')}")
    return "\n\n".join(lines)

def parse_result(text, questions):
    """从模型输出里抠 JSON 并校验/钳制分数。失败抛 ValueError。"""
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        raise ValueError("模型未返回 JSON")
    data = json.loads(m.group(0))
    if data.get("blank"):
        return {"blank": True, "items": [], "total": 0}
    by_num = {str(q["number"]): q for q in questions}
    items, total = [], 0.0
    for it in data.get("items", []):
        num = str(it.get("number", ""))
        q = by_num.get(num)
        if not q:
            continue
        score = max(0.0, min(float(it.get("score", 0)), float(q["max_score"])))
        items.append({"number": num, "score": score, "reason": str(it.get("reason", ""))[:500]})
        total += score
    if not items:
        raise ValueError("模型 JSON 里没有可识别的小题分数")
    deductions = []
    for d in data.get("deductions") or []:
        try: pts = max(0.0, float(d.get("points", 0)))
        except Exception: continue
        if pts:
            deductions.append({"type": str(d.get("type", ""))[:20], "points": pts,
                               "detail": str(d.get("detail", ""))[:200]})
    total = max(0.0, total - sum(d["points"] for d in deductions))
    out = {"blank": False, "items": items, "total": round(total, 2), "deductions": deductions}
    for k in ("band", "suspected_template", "suspected_errors", "strengths", "improvements"):
        if k in data:
            out[k] = data[k]
    return out

def call_model(cfg, image_path, questions, prompt=None):
    mime = mimetypes.guess_type(image_path)[0] or "image/jpeg"
    with open(image_path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode()
    body = {
        "model": cfg["model"], "temperature": 0,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": (prompt or PROMPT).format(questions=_questions_text(questions))
             if "{questions}" in (prompt or PROMPT) else
             (prompt + "\n\n题目与采分点如下：\n" + _questions_text(questions))},
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
        ]}],
    }
    req = urllib.request.Request(
        cfg["base_url"] + "/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {cfg['api_key']}"})
    with urllib.request.urlopen(req, timeout=180) as resp:
        data = json.loads(resp.read().decode())
    return parse_result(data["choices"][0]["message"]["content"], questions)

def dual_grade(image_path, questions, threshold):
    """返回 dict(status, score_a, score_b, final_score, detail_a, detail_b, is_blank, error)。
    分差 <= 阈值取均分定稿（status=graded）；> 阈值进待复核（needs_review，final 为空等教师终评）。"""
    results, errors = {}, {}
    for which in ("A", "B"):
        cfg = config.model_config(which)
        if not cfg["api_key"] or not cfg["model"]:
            errors[which] = f"模型{which}未配置（.env 里填 API Key 与模型名），或先用 Demo 模式体验"
            continue
        try:
            results[which] = call_model(cfg, image_path, questions)
        except Exception as e:  # 网络/解析/接口错误都只标记这一份
            errors[which] = f"模型{which}调用失败：{type(e).__name__}: {e}"[:300]
    if len(results) < 2:
        return {"status": "error", "score_a": None, "score_b": None, "final_score": None,
                "detail_a": results.get("A"), "detail_b": results.get("B"),
                "is_blank": 0, "error": "；".join(errors.values())}
    a, b = results["A"], results["B"]
    if a["blank"] and b["blank"]:
        return {"status": "blank", "score_a": 0, "score_b": 0, "final_score": 0,
                "detail_a": a, "detail_b": b, "is_blank": 1, "error": ""}
    diff = abs(a["total"] - b["total"])
    if diff > float(threshold):
        return {"status": "needs_review", "score_a": a["total"], "score_b": b["total"],
                "final_score": None, "detail_a": a, "detail_b": b, "is_blank": 0, "error": ""}
    return {"status": "graded", "score_a": a["total"], "score_b": b["total"],
            "final_score": round((a["total"] + b["total"]) / 2, 2),
            "detail_a": a, "detail_b": b, "is_blank": 0, "error": ""}


# ---------- 五人格模式 ----------
PERSONAS = [  # (人格名, gems 文件)；提示词以 gems/*.md 为唯一来源，避免两处维护漂移
    ("严苛的阅卷组长", "01-strict-leader.md"),
    ("一线高中语文老师", "02-frontline-teacher.md"),
    ("文学编辑", "03-literary-editor.md"),
    ("思辨派教授", "04-thinking-professor.md"),
    ("守规矩的高考阅卷员", "05-by-the-book.md"),
]

def _persona_prompt(fname):
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gems", fname)
    with open(path, encoding="utf-8") as f:
        return f.read()

def trimmed_mean(totals):
    """五分去一个最高、一个最低，中间三个取平均。返回 (均分, 被去掉的下标集合)。"""
    order = sorted(range(len(totals)), key=lambda i: totals[i])
    dropped = {order[0], order[-1]}
    kept = [totals[i] for i in order[1:-1]]
    return round(sum(kept) / len(kept), 2), dropped

def five_grade(image_path, questions, total_score):
    """五人格独立评分：同一个模型、五份人格提示词（gems/*.md），去极值取均分。
    单模型是为了避免不同厂商模型本身的给分尺度差污染人格差异（实测见 docs/five-persona-test-report.md），
    客户也只需配一套 MODEL_*。极差 > 12 或任一满分 → needs_review 不自动定稿。
    任一人格失败 → error 可重试（保留已成功原始分）。"""
    entries, errors = [], []
    cfg = config.single_model_config()
    for name, fname in PERSONAS:
        if not cfg["api_key"] or not cfg["model"]:
            errors.append(f"{name}：模型未配置（.env 里填 MODEL_API_KEY 与 MODEL_NAME），或先用 Demo 模式体验")
            continue
        try:
            r = call_model(cfg, image_path, questions, prompt=_persona_prompt(fname))
            entries.append({"persona": name, "total": r["total"], "detail": r, "dropped": False})
        except Exception as e:
            errors.append(f"{name}调用失败：{type(e).__name__}: {e}"[:300])
    detail_five = {"personas": entries, "trimmed_mean": None, "range": None}
    base = {"score_a": None, "score_b": None, "detail_a": None, "detail_b": None,
            "detail_five": detail_five, "is_blank": 0}
    if len(entries) < 5:
        return {**base, "status": "error", "final_score": None, "error": "；".join(errors)}
    if all(e["detail"].get("blank") for e in entries):
        return {**base, "status": "blank", "final_score": 0, "is_blank": 1, "error": ""}
    totals = [e["total"] for e in entries]
    mean, dropped = trimmed_mean(totals)
    for i in dropped:
        entries[i]["dropped"] = True
    detail_five.update(trimmed_mean=mean, range=round(max(totals) - min(totals), 2))
    # detail_a 放中位人格的明细，供统计页逐小题口径复用（取舍见 gems/README）
    median = sorted(entries, key=lambda e: e["total"])[2]
    base["detail_a"] = median["detail"]
    if detail_five["range"] > 12 or any(t >= float(total_score) for t in totals):
        return {**base, "status": "needs_review", "final_score": None, "error": ""}
    return {**base, "status": "graded", "final_score": mean, "error": ""}
