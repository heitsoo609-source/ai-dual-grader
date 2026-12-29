"""AI 双评阅卷系统 —— 本地教师阅卷工作台。
启动：python3 app.py（或双击 start.bat / ./start.sh），浏览器打开 http://127.0.0.1:8765
零第三方依赖：http.server + sqlite3。数据只存本机 data/，Key 只读本机 .env。"""
import json, os, re, csv, io, base64, webbrowser, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, unquote
import db, config, grader, demo

BASE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(BASE, "static")
MIME = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
        ".js": "text/javascript; charset=utf-8", ".png": "image/png",
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}

class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # 安静一点，只打一行
        print(f"{self.command} {self.path}")

    # ---------- 工具 ----------
    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)

    def read_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not n: return {}
        try: return json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception: return {}

    def send_file(self, path):
        if not os.path.isfile(path):
            return self.send_json({"error": "not found"}, 404)
        data = open(path, "rb").read()
        self.send_response(200)
        self.send_header("Content-Type", MIME.get(os.path.splitext(path)[1].lower(), "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers(); self.wfile.write(data)

    # ---------- 路由 ----------
    def do_GET(self):
        p = urlparse(self.path).path
        if p in ("/", "/index.html"):
            return self.send_file(os.path.join(STATIC, "index.html"))
        if p.startswith("/static/"):
            name = os.path.basename(unquote(p))
            return self.send_file(os.path.join(STATIC, name))
        if p.startswith("/uploads/"):
            name = os.path.basename(unquote(p))
            return self.send_file(os.path.join(db.UPLOAD_DIR, name))
        if p == "/api/config/status":
            a, b = config.model_config("A"), config.model_config("B")
            return self.send_json({"has_key": config.has_key(), "grade_mode": config.grade_mode(),
                                   "model": config.single_model_config()["model"] or None,
                                   "model_a": a["model"] or None, "model_b": b["model"] or None})
        if p == "/api/exams":
            return self.send_json(db.rows(
                "SELECT e.*, (SELECT COUNT(*) FROM papers WHERE exam_id=e.id) paper_count,"
                " (SELECT COUNT(*) FROM papers WHERE exam_id=e.id AND status='needs_review') review_count"
                " FROM exams e ORDER BY e.id DESC"))
        m = re.match(r"^/api/exams/(\d+)/(questions|papers|stats|export\.csv)$", p)
        if m:
            eid, kind = int(m.group(1)), m.group(2)
            if kind == "questions":
                return self.send_json(db.rows("SELECT * FROM questions WHERE exam_id=? ORDER BY sort,id", (eid,)))
            if kind == "papers":
                return self.send_json([db.paper_public(x) for x in
                                       db.rows("SELECT * FROM papers WHERE exam_id=? ORDER BY id", (eid,))])
            if kind == "stats":
                return self.send_json(self.stats(eid))
            if kind == "export.csv":
                return self.export_csv(eid)
        return self.send_json({"error": "not found"}, 404)

    def do_POST(self):
        p = urlparse(self.path).path
        body = self.read_json()
        if p == "/api/demo/load":
            if body.get("mode") == "five" or (not body.get("mode") and config.grade_mode() == "five"):
                return self.send_json({"exam_id": demo.load_demo_five(), "mode": "five"})
            return self.send_json({"exam_id": demo.load_demo(), "mode": "dual"})
        if p == "/api/exams":
            eid = db.execute("INSERT INTO exams(title,subject,total_score,threshold) VALUES(?,?,?,?)",
                             (body.get("title") or "未命名考试", body.get("subject", ""),
                              float(body.get("total_score") or 100), float(body.get("threshold", 2))))
            return self.send_json({"id": eid})
        if p == "/api/presets/gaokao-composition":
            # 高考作文一键预设：语文/满分60/阈值6 + 内容·表达·发展三项各20。
            # 量表要点出自 docs/gaokao-composition-rubric.md；评分模式由 .env 的
            # GRADE_MODE 决定（作文推荐 five 单模型五人格），这里不改用户配置，
            # 只把当前模式回给前端提示。
            eid = db.execute("INSERT INTO exams(title,subject,total_score,threshold) VALUES(?,?,?,?)",
                             (body.get("title") or "高考作文·五人格评分", "语文", 60, 6))
            preset_qs = [
                ("内容", "题意 / 中心 / 内容充实度", 20,
                 "是否符合材料范围、情境与任务指令；中心是否明确突出；内容是否充实，思想感情是否健康真挚。"
                 "二元或多则材料题只写一边、只用一则，内容不得进一等。",
                 "一等16-20 符合题意·中心突出·内容充实；二等11-15 符合题意·中心明确·内容较充实；"
                 "三等6-10 基本符合题意·中心基本明确·内容单薄；四等0-5 偏离题意·中心不明确·内容不当。"
                 "与材料沾边的套作内容三等及以下。"),
                ("表达", "文体 / 结构 / 语言 / 卷面", 20,
                 "是否符合文体要求；结构是否严谨完整、层次推进；语言是否流畅准确；图片输入时看书写清晰度。",
                 "一等16-20 符合文体·结构严谨·语言流畅·字迹工整；二等11-15 符合文体·结构完整·语言通顺；"
                 "三等6-10 基本符合文体·结构基本完整·语言基本通顺；四等0-5 不符合文体·结构混乱·语病多。"
                 "内容与表达应在相同或相邻等级。"),
                ("发展", "深刻 / 丰富 / 有文采 / 有创意", 20,
                 "16个评分点：深刻（透过现象深入本质/揭示内在关系/观点有启发性）、"
                 "丰富（材料丰富/论据充足/形象丰满/意境深远）、有文采（用词贴切/句式灵活/善用修辞/文句有表现力）、"
                 "有创意（见解新颖/材料新鲜/构思新巧/推理想象独到/有个性特征）。不求全面，给分须点名命中点并引原文。",
                 "一等16-20 深刻·丰富·有文采·有创意；二等11-15 较深刻·较丰富·较有文采·较有创意；"
                 "三等6-10 略显深刻/丰富/文采/创意；四等0-5 仅个别语句有深意或新意。"
                 "发展不跨越基础等级往上跳；套作、抄袭、残篇不给发展分。"
                 "扣分单独列：缺标题扣2；不足800字每少50字扣1；错别字每个扣1（重复不计）；标点错误多酌情扣。"),
            ]
            for i, (num, title, mx, ref, pts) in enumerate(preset_qs):
                db.execute("INSERT INTO questions(exam_id,number,title,max_score,reference_answer,scoring_points,sort)"
                           " VALUES(?,?,?,?,?,?,?)", (eid, num, title, mx, ref, pts, i))
            return self.send_json({"id": eid, "exam_id": eid, "grade_mode": config.grade_mode()})
        m = re.match(r"^/api/exams/(\d+)/(copy|questions|papers|grade_all)$", p)
        if m:
            eid, kind = int(m.group(1)), m.group(2)
            if kind == "copy":
                e = db.one("SELECT * FROM exams WHERE id=?", (eid,))
                if not e: return self.send_json({"error": "考试不存在"}, 404)
                nid = db.execute("INSERT INTO exams(title,subject,total_score,threshold) VALUES(?,?,?,?)",
                                 (e["title"] + "（副本）", e["subject"], e["total_score"], e["threshold"]))
                for q in db.rows("SELECT * FROM questions WHERE exam_id=? ORDER BY sort,id", (eid,)):
                    db.execute("INSERT INTO questions(exam_id,number,title,max_score,reference_answer,scoring_points,sort)"
                               " VALUES(?,?,?,?,?,?,?)",
                               (nid, q["number"], q["title"], q["max_score"], q["reference_answer"], q["scoring_points"], q["sort"]))
                return self.send_json({"id": nid})
            if kind == "questions":
                qid = db.execute("INSERT INTO questions(exam_id,number,title,max_score,reference_answer,scoring_points,sort)"
                                 " VALUES(?,?,?,?,?,?,?)",
                                 (eid, str(body.get("number") or ""), body.get("title", ""),
                                  float(body.get("max_score") or 10), body.get("reference_answer", ""),
                                  body.get("scoring_points", ""), int(body.get("sort") or 0)))
                return self.send_json({"id": qid})
            if kind == "papers":  # 批量导入：{files:[{filename,data(base64或dataURL),student_name}]}
                created = []
                for f in body.get("files", []):
                    raw = f.get("data", "")
                    if "," in raw and raw.startswith("data:"):
                        raw = raw.split(",", 1)[1]
                    try: data = base64.b64decode(raw)
                    except Exception: continue
                    ext = os.path.splitext(f.get("filename", "paper.jpg"))[1].lower() or ".jpg"
                    if ext not in (".jpg", ".jpeg", ".png", ".webp"): ext = ".jpg"
                    code = db.anon_code(f.get("filename", ""))
                    fname = code.lower() + ext
                    os.makedirs(db.UPLOAD_DIR, exist_ok=True)
                    with open(os.path.join(db.UPLOAD_DIR, fname), "wb") as out:
                        out.write(data)
                    pid = db.execute("INSERT INTO papers(exam_id,anon_code,student_name,image_path) VALUES(?,?,?,?)",
                                     (eid, code, f.get("student_name", ""), fname))
                    created.append({"id": pid, "anon_code": code})
                return self.send_json({"created": created})
            if kind == "grade_all":
                ids = [r["id"] for r in db.rows(
                    "SELECT id FROM papers WHERE exam_id=? AND status IN ('pending','error')", (eid,))]
                return self.send_json({"results": [self.grade_paper(i) for i in ids]})
        m = re.match(r"^/api/papers/(\d+)/(grade|finalize)$", p)
        if m:
            pid, kind = int(m.group(1)), m.group(2)
            if kind == "grade":
                return self.send_json(self.grade_paper(pid))
            # 教师终评定稿：{items:[{number,score}], note?} 或 {final_score}
            paper = db.one("SELECT * FROM papers WHERE id=?", (pid,))
            if not paper: return self.send_json({"error": "答卷不存在"}, 404)
            items = body.get("items") or []
            total = body.get("final_score")
            if total is None:
                total = round(sum(float(i.get("score") or 0) for i in items), 2)
            db.execute("UPDATE papers SET status='finalized', final_score=?, final_detail=?, error='' WHERE id=?",
                       (float(total), json.dumps({"items": items, "note": body.get("note", "")},
                                                  ensure_ascii=False), pid))
            return self.send_json(db.paper_public(db.one("SELECT * FROM papers WHERE id=?", (pid,))))
        return self.send_json({"error": "not found"}, 404)

    def do_PUT(self):
        p = urlparse(self.path).path; body = self.read_json()
        m = re.match(r"^/api/exams/(\d+)$", p)
        if m:
            db.execute("UPDATE exams SET title=?,subject=?,total_score=?,threshold=? WHERE id=?",
                       (body.get("title", ""), body.get("subject", ""),
                        float(body.get("total_score") or 100), float(body.get("threshold", 2)), int(m.group(1))))
            return self.send_json({"ok": True})
        m = re.match(r"^/api/questions/(\d+)$", p)
        if m:
            db.execute("UPDATE questions SET number=?,title=?,max_score=?,reference_answer=?,scoring_points=? WHERE id=?",
                       (str(body.get("number", "")), body.get("title", ""), float(body.get("max_score") or 10),
                        body.get("reference_answer", ""), body.get("scoring_points", ""), int(m.group(1))))
            return self.send_json({"ok": True})
        m = re.match(r"^/api/papers/(\d+)$", p)  # 改姓名映射
        if m:
            db.execute("UPDATE papers SET student_name=? WHERE id=?",
                       (body.get("student_name", ""), int(m.group(1))))
            return self.send_json({"ok": True})
        return self.send_json({"error": "not found"}, 404)

    def do_DELETE(self):
        p = urlparse(self.path).path
        for pat, table in ((r"^/api/exams/(\d+)$", "exams"),
                           (r"^/api/questions/(\d+)$", "questions"),
                           (r"^/api/papers/(\d+)$", "papers")):
            m = re.match(pat, p)
            if m:
                if table == "exams":
                    db.execute("DELETE FROM papers WHERE exam_id=?", (int(m.group(1)),))
                    db.execute("DELETE FROM questions WHERE exam_id=?", (int(m.group(1)),))
                db.execute(f"DELETE FROM {table} WHERE id=?", (int(m.group(1)),))
                return self.send_json({"ok": True})
        return self.send_json({"error": "not found"}, 404)

    # ---------- 业务 ----------
    def grade_paper(self, pid):
        paper = db.one("SELECT * FROM papers WHERE id=?", (pid,))
        if not paper: return {"id": pid, "error": "答卷不存在"}
        exam = db.one("SELECT * FROM exams WHERE id=?", (paper["exam_id"],))
        questions = db.rows("SELECT * FROM questions WHERE exam_id=? ORDER BY sort,id", (paper["exam_id"],))
        if not questions:
            return {"id": pid, "error": "先添加题目与采分点"}
        img = os.path.join(db.UPLOAD_DIR, paper["image_path"])
        if config.grade_mode() == "five":
            result = grader.five_grade(img, questions, exam["total_score"] if exam else 60)
        else:
            result = grader.dual_grade(img, questions, exam["threshold"] if exam else 2)
            result.setdefault("detail_five", None)
        db.execute("UPDATE papers SET status=?,score_a=?,score_b=?,final_score=?,detail_a=?,detail_b=?,"
                   "detail_five=?,grade_mode=?,is_blank=?,error=? WHERE id=?",
                   (result["status"], result["score_a"], result["score_b"], result["final_score"],
                    json.dumps(result["detail_a"], ensure_ascii=False) if result["detail_a"] else "",
                    json.dumps(result["detail_b"], ensure_ascii=False) if result["detail_b"] else "",
                    json.dumps(result["detail_five"], ensure_ascii=False) if result.get("detail_five") else "",
                    config.grade_mode(), result["is_blank"], result["error"], pid))
        return db.paper_public(db.one("SELECT * FROM papers WHERE id=?", (pid,)))

    def stats(self, eid):
        exam = db.one("SELECT * FROM exams WHERE id=?", (eid,))
        questions = db.rows("SELECT * FROM questions WHERE exam_id=? ORDER BY sort,id", (eid,))
        papers = [db.paper_public(x) for x in db.rows("SELECT * FROM papers WHERE exam_id=?", (eid,))]
        scored = [p for p in papers if p["final_score"] is not None and p["status"] != "blank"]  # 平均分不含空白卷
        per_q = []
        for q in questions:
            vals = []
            for p in papers:
                detail = (p.get("final_detail") or {}).get("items") or \
                         (p.get("detail_a") or {}).get("items") or []
                for it in detail:
                    if str(it.get("number")) == str(q["number"]):
                        vals.append(float(it["score"]))
            avg = round(sum(vals) / len(vals), 2) if vals else None
            per_q.append({"number": q["number"], "max_score": q["max_score"], "avg": avg,
                          "rate": round(avg / q["max_score"], 3) if avg is not None and q["max_score"] else None,
                          "count": len(vals)})
        buckets = {}
        if exam and scored:
            step = max(1.0, float(exam["total_score"]) / 10)
            for p in scored:
                b = int(min(p["final_score"] // step, 9) * step)
                buckets[b] = buckets.get(b, 0) + 1
        return {"exam": exam, "total_papers": len(papers),
                "needs_review": sum(1 for p in papers if p["status"] == "needs_review"),
                "finalized": sum(1 for p in papers if p["status"] in ("graded", "finalized", "blank")),
                "blank": sum(1 for p in papers if p["status"] == "blank"),
                "error": sum(1 for p in papers if p["status"] == "error"),
                "pending": sum(1 for p in papers if p["status"] == "pending"),
                "avg_total": round(sum(p["final_score"] for p in scored) / len(scored), 2) if scored else None,
                "per_question": per_q,
                "distribution": [{"range_start": k, "count": buckets[k]} for k in sorted(buckets)]}

    def export_csv(self, eid):
        questions = db.rows("SELECT * FROM questions WHERE exam_id=? ORDER BY sort,id", (eid,))
        papers = [db.paper_public(x) for x in
                  db.rows("SELECT * FROM papers WHERE exam_id=? ORDER BY id", (eid,))]
        buf = io.StringIO(); w = csv.writer(buf)
        w.writerow(["匿名编号", "姓名"] + [(f"第{q['number']}题" if str(q["number"]).isdigit() else str(q["number"])) for q in questions] +
                   ["总分", "模型A", "模型B", "五人格分(组长/老师/编辑/教授/阅卷员)", "去极值均分", "状态"])
        for p in papers:
            detail = (p.get("final_detail") or {}).get("items") or \
                     (p.get("detail_a") or {}).get("items") or []
            by_num = {str(i.get("number")): i.get("score") for i in detail}
            five = p.get("detail_five") or {}
            five_scores = "/".join(str(e["total"]) + ("(去掉)" if e.get("dropped") else "")
                                   for e in five.get("personas", []))
            w.writerow([p["anon_code"], p["student_name"]] +
                       [by_num.get(str(q["number"]), "") for q in questions] +
                       [p["final_score"] if p["final_score"] is not None else "",
                        p["score_a"] if p["score_a"] is not None else "",
                        p["score_b"] if p["score_b"] is not None else "",
                        five_scores, five.get("trimmed_mean") if five.get("trimmed_mean") is not None else "",
                        p["status"]])
        body = ("﻿" + buf.getvalue()).encode("utf-8")  # BOM 让 Excel 正确识别中文
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="exam-{eid}-scores.csv"')
        self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)

def main():
    db.init_db()
    port = config.port()
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}"
    print(f"AI 双评阅卷系统已启动：{url}（Ctrl+C 停止）")
    if os.environ.get("NO_BROWSER") != "1":
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")

if __name__ == "__main__":
    main()
