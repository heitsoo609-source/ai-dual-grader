"""配置：从本机 .env 读取（不依赖第三方 dotenv）。Key 只存本机，永不入库、永不回传前端。"""
import os
BASE = os.path.dirname(os.path.abspath(__file__))

def load_env():
    env = dict(os.environ)
    path = os.path.join(BASE, ".env")
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    return env

ENV = load_env()

def get(name, default=""):
    return ENV.get(name, default)

def model_config(which):
    """which = 'A' 或 'B'。B 未配时回退到 A 的接口、模型名可用 MODEL_B 单独指定。"""
    base = get(f"MODEL_{which}_BASE_URL") or get("OPENAI_BASE_URL", "https://api.openai.com/v1")
    key = get(f"MODEL_{which}_API_KEY") or get("OPENAI_API_KEY", "")
    model = get(f"MODEL_{which}_NAME") or get("OPENAI_MODEL", "")
    return {"base_url": base.rstrip("/"), "api_key": key, "model": model}

def single_model_config():
    """五人格模式专用：一套模型配置打天下（同一模型、五份人格提示词），客户只需配一组。
    优先级 MODEL_* > OPENAI_*（通用）> MODEL_A_*（兼容旧配置）。"""
    base = (get("MODEL_BASE_URL") or get("OPENAI_BASE_URL")
            or get("MODEL_A_BASE_URL") or "https://api.openai.com/v1")
    key = get("MODEL_API_KEY") or get("OPENAI_API_KEY") or get("MODEL_A_API_KEY", "")
    model = get("MODEL_NAME") or get("OPENAI_MODEL") or get("MODEL_A_NAME", "")
    return {"base_url": base.rstrip("/"), "api_key": key, "model": model}

def has_key():
    if grade_mode() == "five":  # 五评只看单模型那一套
        c = single_model_config()
        return bool(c["api_key"] and c["model"])
    a, b = model_config("A"), model_config("B")
    return bool(a["api_key"] and a["model"] and b["api_key"] and b["model"])

def port():
    try: return int(get("PORT", "8765"))
    except ValueError: return 8765

def grade_mode():
    """评分模式：dual=双评（默认），five=五人格去极值。"""
    return "five" if get("GRADE_MODE", "dual").strip().lower() == "five" else "dual"
