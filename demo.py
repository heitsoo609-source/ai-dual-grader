"""Demo 模式：没配 Key 也能一键看完整流程。示例数据全虚构，占位图由纯标准库生成 PNG。"""
import os, struct, zlib, json
import db

def _png(width, height, rgb):
    """生成一张纯色 PNG（带简单横线模拟答题纸），无第三方库。"""
    raw = b""
    for y in range(height):
        line = bytes(rgb) * width
        if y % 48 == 47:  # 横线
            line = bytes((180, 190, 210)) * width
        raw += b"\x00" + line
    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw))
            + chunk(b"IEND", b""))

# (姓名, A各小题, B各小题, 颜色) —— 第3份分差 5 分 > 阈值2，进待复核；第6份空白
SAMPLES = [
    ("示例学生甲", [9, 8], [9, 7], (250, 248, 240)),
    ("示例学生乙", [7, 6], [7, 6], (245, 250, 245)),
    ("示例学生丙", [8, 9], [6, 6], (255, 246, 235)),   # A=17 B=12 分差5 → 待复核
    ("示例学生丁", [5, 4], [6, 4], (240, 245, 255)),
    ("示例学生戊", [10, 9], [10, 10], (252, 240, 248)),
    ("示例学生己", None, None, (255, 255, 255)),        # 空白卷
]
REASONS = ["采分点基本齐全，表述准确", "要点命中，论述略简", "部分要点缺失", "答到核心概念"]

def load_demo():
    """载入示例考试（重复点击会新建一份，不覆盖用户数据）。返回 exam_id。"""
    exam_id = db.execute(
        "INSERT INTO exams(title,subject,total_score,threshold) VALUES(?,?,?,?)",
        ("【Demo】示例考试·历史材料题", "历史", 20, 2))
    qs = [("1", "概括材料反映的历史现象", 10, "（示例参考答案）现象概括准确、结合材料即可。",
           "现象概括4分；结合材料3分；表述条理3分"),
          ("2", "分析其形成原因", 10, "（示例参考答案）从政治、经济两方面作答。",
           "政治原因5分；经济原因5分")]
    for i, (num, title, mx, ref, pts) in enumerate(qs):
        db.execute("INSERT INTO questions(exam_id,number,title,max_score,reference_answer,scoring_points,sort)"
                   " VALUES(?,?,?,?,?,?,?)", (exam_id, num, title, mx, ref, pts, i))
    os.makedirs(db.UPLOAD_DIR, exist_ok=True)
    for idx, (name, a_scores, b_scores, color) in enumerate(SAMPLES):
        code = db.anon_code(name)
        fname = f"demo-{exam_id}-{idx+1}.png"
        with open(os.path.join(db.UPLOAD_DIR, fname), "wb") as f:
            f.write(_png(640, 800, color))
        if a_scores is None:
            status, sa, sb, final, blank = "blank", 0, 0, 0, 1
            da = db_ = {"blank": True, "items": [], "total": 0}
        else:
            def detail(scores):
                return {"blank": False, "total": sum(scores), "items": [
                    {"number": str(i + 1), "score": s, "reason": REASONS[(idx + i) % len(REASONS)]}
                    for i, s in enumerate(scores)]}
            da, db_ = detail(a_scores), detail(b_scores)
            sa, sb, blank = sum(a_scores), sum(b_scores), 0
            if abs(sa - sb) > 2:
                status, final = "needs_review", None
            else:
                status, final = "graded", round((sa + sb) / 2, 2)
        db.execute("INSERT INTO papers(exam_id,anon_code,student_name,image_path,status,"
                   "score_a,score_b,final_score,detail_a,detail_b,is_blank) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                   (exam_id, code, name, fname, status, sa, sb, final,
                    json.dumps(da, ensure_ascii=False), json.dumps(db_, ensure_ascii=False), blank))
    return exam_id

# ---------- 五人格 Demo ----------
# (姓名, 五人格总分[组长,老师,编辑,教授,阅卷员], 颜色)
# 甲：编辑给 56 明显极端高分被去掉，组长 44 最低被去掉，中间 47/46/45 均分 46（极差12不超限，正常定稿）
# 丙：极差 54-38=16 > 12 → 待复核；己：空白
FIVE_SAMPLES = [
    ("示例学生甲", [44, 47, 56, 46, 45], (250, 248, 240)),
    ("示例学生乙", [50, 52, 51, 49, 50], (245, 250, 245)),
    ("示例学生丙", [38, 47, 54, 44, 45], (255, 246, 235)),  # 极差16 → 待复核
    ("示例学生丁", [40, 42, 41, 39, 41], (240, 245, 255)),
    ("示例学生戊", [53, 54, 55, 52, 53], (252, 240, 248)),
    ("示例学生己", None, (255, 255, 255)),                    # 空白卷
]
PERSONA_NAMES = ["严苛的阅卷组长", "一线高中语文老师", "文学编辑", "思辨派教授", "守规矩的高考阅卷员"]
FIVE_REASONS = {
    "严苛的阅卷组长": "审题基本准，发展分证据不足，压一档",
    "一线高中语文老师": "结构立得住，结尾扣题可再具体",
    "文学编辑": "有一两句真句子，语言有个人声音",
    "思辨派教授": "分论点有推进，思辨深度中等",
    "守规矩的高考阅卷员": "逐项对表，二类文上沿",
}

def _split_total(total):
    """把总分拆成内容/表达/发展三项（各≤20），模拟分项分。"""
    content = min(20, round(total * 0.36))
    expr = min(20, round(total * 0.34))
    dev = total - content - expr
    if dev > 20:
        dev, expr = 20, total - content - 20
    return [content, expr, dev]

def load_demo_five():
    """五人格 Demo：高考作文示例考试（内容/表达/发展各20），模拟五分+去极值。返回 exam_id。"""
    exam_id = db.execute(
        "INSERT INTO exams(title,subject,total_score,threshold) VALUES(?,?,?,?)",
        ("【Demo·五人格】示例考试·高考作文", "语文", 60, 6))
    qs = [("内容", "题意/中心/充实度", 20, "（示例）材料核心概念及关系，任务指令回应。",
           "一等16-20；二等11-15；三等6-10；四等0-5"),
          ("表达", "文体/结构/语言/卷面", 20, "（示例）结构推进、语言流畅。",
           "一等16-20；二等11-15；三等6-10；四等0-5"),
          ("发展", "深刻/丰富/有文采/有创意", 20, "（示例）点名命中评分点并引原文。",
           "一等16-20；二等11-15；三等6-10；四等0-5")]
    for i, (num, title, mx, ref, pts) in enumerate(qs):
        db.execute("INSERT INTO questions(exam_id,number,title,max_score,reference_answer,scoring_points,sort)"
                   " VALUES(?,?,?,?,?,?,?)", (exam_id, num, title, mx, ref, pts, i))
    os.makedirs(db.UPLOAD_DIR, exist_ok=True)
    for idx, (name, totals, color) in enumerate(FIVE_SAMPLES):
        code = db.anon_code(name + "-five")
        fname = f"demo-five-{exam_id}-{idx+1}.png"
        with open(os.path.join(db.UPLOAD_DIR, fname), "wb") as f:
            f.write(_png(640, 800, color))
        if totals is None:
            entries = [{"persona": p, "total": 0, "dropped": False,
                        "detail": {"blank": True, "items": [], "total": 0}} for p in PERSONA_NAMES]
            detail_five = {"personas": entries, "trimmed_mean": 0, "range": 0}
            status, final, blank, da = "blank", 0, 1, entries[2]["detail"]
        else:
            order = sorted(range(5), key=lambda i: totals[i])
            dropped = {order[0], order[-1]}
            kept = [totals[i] for i in order[1:-1]]
            mean = round(sum(kept) / 3, 2)
            entries = []
            for i, (p, t) in enumerate(zip(PERSONA_NAMES, totals)):
                items = [{"number": n, "score": s, "reason": FIVE_REASONS[p]}
                         for n, s in zip(["内容", "表达", "发展"], _split_total(t))]
                entries.append({"persona": p, "total": t, "dropped": i in dropped,
                                "detail": {"blank": False, "items": items, "total": t, "deductions": []}})
            detail_five = {"personas": entries, "trimmed_mean": mean,
                           "range": round(max(totals) - min(totals), 2)}
            blank = 0
            da = sorted(entries, key=lambda e: e["total"])[2]["detail"]
            if detail_five["range"] > 12 or any(t >= 60 for t in totals):
                status, final = "needs_review", None
            else:
                status, final = "graded", mean
        db.execute("INSERT INTO papers(exam_id,anon_code,student_name,image_path,status,"
                   "score_a,score_b,final_score,detail_a,detail_b,detail_five,grade_mode,is_blank)"
                   " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (exam_id, code, name, fname, status, None, None, final,
                    json.dumps(da, ensure_ascii=False), "",
                    json.dumps(detail_five, ensure_ascii=False), "five", blank))
    return exam_id
