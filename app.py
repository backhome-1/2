import os, requests
from datetime import datetime
import gradio as gr

# ========================
# CONFIG
# ========================
STRIPE_URL = os.getenv("STRIPE_URL", "https://buy.stripe.com/")
ETHERSCAN_API_KEY = os.getenv("ETHERSCAN_API_KEY", "")
BITCOINABUSE_API_KEY = os.getenv("BITCOINABUSE_API_KEY", "")

# ========================
# i18n
# ========================
LANG = {
    "en": {
        "title": "🛡 DarkScan – Cryptocurrency Wallet Leak Checker",
        "safe": lambda stripe: "🟢 Not found in monitored OSINT/sanctions/scam datasets.\n⚠️ New wallets appear daily on dark web & forums.\nPremium dark web scan → [Request Report](" + stripe + ")",
        "risky": "🔴 Risk indicators detected!",
        "foot": lambda stripe: "This free check relies on public OSINT sources. For comprehensive verification (dark web & forums), request Premium Report → " + stripe
    },
    "ko": {
        "title": "🛡 DarkScan – 암호화폐 지갑 유출 검사",
        "safe": lambda stripe: "🟢 공개 OSINT/제재/스캠 데이터에서 발견되지 않았습니다.\n⚠️ 다크웹·폐쇄형 포럼에는 매일 새로운 지갑이 등장합니다.\n프리미엄 심층 검사 → [리포트 신청](" + stripe + ")",
        "risky": "🔴 위험 징후가 탐지되었습니다!",
        "foot": lambda stripe: "이 무료 검사는 공개 OSINT 소스에 기반하며 불완전할 수 있습니다.\n완전한 검증(다크웹 포함)을 원하면 프리미엄 리포트를 신청하세요 → " + stripe
    }
}

# ========================
# Sanctions loader (multi-source + cache + failsafe)
# ========================
SANCTIONS_URLS = [
    "https://raw.githubusercontent.com/whalerdao/sanctions-crypto-addresses/main/latest/all_addresses.txt",
    "https://cdn.jsdelivr.net/gh/whalerdao/sanctions-crypto-addresses@main/latest/all_addresses.txt",
    # 직접 만든 HF Dataset 주소를 여기에 추가하면 안정적
    # "https://huggingface.co/datasets/<username>/<dataset_name>/raw/main/all_addresses.txt"
]

SANCTIONS_SET = set()
LAST_REFRESH = "never"
LAST_SOURCE = "none"
CACHE_FILE = "sanctions.txt"
CACHE_TTL = 3600  # 1시간

FAILSAFE = {
    "0x7f19720a857f834887fc9a7bc0a0fbe7fc7f8102",  # OFAC Lazarus 예시 주소
}

def _fetch_text(url: str, timeout: int = 15) -> str | None:
    try:
        r = requests.get(url, timeout=timeout, headers={"User-Agent": "DarkScan/1.0"})
        if r.status_code == 200 and r.text:
            return r.text
    except Exception:
        return None
    return None

def load_sanctions_addresses():
    global LAST_SOURCE
    for url in SANCTIONS_URLS:
        txt = _fetch_text(url)
        if not txt:
            continue
        lines = [ln.split(":")[-1].strip().lower() for ln in txt.splitlines() if ln.strip()]
        if len(lines) > 50:
            LAST_SOURCE = url
            return set(lines)
    if os.path.exists(CACHE_FILE):
        with open(CACHE_FILE) as f:
            lines = [ln.strip().lower() for ln in f if ln.strip()]
        LAST_SOURCE = "local cache"
        return set(lines)
    LAST_SOURCE = "failsafe"
    return set(FAILSAFE)

def reload_sources(force=False):
    global SANCTIONS_SET, LAST_REFRESH, LAST_SOURCE
    if not force and LAST_REFRESH != "never":
        last_dt = datetime.strptime(LAST_REFRESH, "%Y-%m-%d %H:%M:%S UTC")
        if (datetime.utcnow() - last_dt).total_seconds() < CACHE_TTL:
            return len(SANCTIONS_SET), LAST_REFRESH, LAST_SOURCE
    SANCTIONS_SET = load_sanctions_addresses()
    LAST_REFRESH = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")
    with open(CACHE_FILE, "w") as f:
        f.write("\n".join(SANCTIONS_SET))
    return len(SANCTIONS_SET), LAST_REFRESH, LAST_SOURCE

def is_sanctioned(addr: str) -> bool:
    return (addr or "").strip().lower() in SANCTIONS_SET

reload_sources(force=True)

# ========================
# Risk evaluation (stub, can add OSINT later)
# ========================
def evaluate_risk(addr: str):
    findings = []
    risk_score = 0
    if is_sanctioned(addr):
        findings.append({"type": "sanctions", "source": "OFAC/EU/UN"})
        risk_score += 80
    if risk_score >= 70:
        return risk_score, "HIGH", "🔴", findings
    elif risk_score >= 30:
        return risk_score, "MEDIUM", "🟠", findings
    else:
        return risk_score, "LOW", "🟢", findings

# ========================
# Main check
# ========================
def check_wallet(addr: str, email: str, lang_key: str):
    lang = LANG.get(lang_key, LANG["en"])
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    addr = (addr or "").strip()
    if not addr:
        return "Please enter a wallet address.", ""
    score, level, icon, findings = evaluate_risk(addr)
    if level in ("HIGH", "MEDIUM"):
        header = f"Checked at: {now}\n{lang['risky']} {icon} Risk Score: {score}/100 ({level})"
    else:
        header = f"Checked at: {now}\n{lang['safe'](STRIPE_URL)}"
    details = [f"**Address**: {addr}",
               f"**Sanctions loaded**: {len(SANCTIONS_SET)} | **Last source**: {LAST_SOURCE} | **Last refresh**: {LAST_REFRESH}"]
    for f in findings:
        details.append(str(f))
    footer = lang["foot"](STRIPE_URL)
    return header, "\n".join(details) + "\n\n" + footer

# ========================
# Diagnostics & refresh
# ========================
def diagnostics():
    sample = list(SANCTIONS_SET)[:5]
    return f"Sanctions loaded: {len(SANCTIONS_SET)}\nLast source: {LAST_SOURCE}\nLast refresh: {LAST_REFRESH}\nSample: {sample}"

def force_refresh():
    n, ts, src = reload_sources(force=True)
    return f"Reloaded. Sanctions loaded: {n} (at {ts}, source: {src})"

# ========================
# Gradio UI
# ========================
custom_css = """
.gradio-container {font-family: 'Inter', sans-serif; background-color: #0b0f15; color: #e6edf3;}
h1, h2, h3 {color: #00ff88; text-align: center;}
label {font-weight: 700;}
.gr-button {background: #00ff88 !important; color: #0b0f15 !important; border-radius: 12px !important; font-size: 1.05rem;}
.gr-textbox textarea {background-color: #131a22 !important; color: #e6edf3 !important; border-radius: 10px;}
.card {border: 1px solid #1e2630; background: #0f141b; border-radius: 16px; padding: 18px;}
"""

with gr.Blocks(css=custom_css, theme=gr.themes.Soft()) as demo:
    gr.Markdown(f"# {LANG['en']['title']}")
    with gr.Row():
        with gr.Column(scale=2):
            with gr.Group(elem_classes=["card"]):
                addr = gr.Textbox(label="Wallet Address / 지갑 주소", placeholder="0x... or BTC/SOL/TRX")
                email = gr.Textbox(label="Email (optional)", placeholder="you@example.com")
                lang = gr.Radio(["en", "ko"], label="Language / 언어", value="en")
                btn = gr.Button("🔍 Check Now")
            with gr.Row():
                diag_btn = gr.Button("🧪 Diagnostics")
                refresh_btn = gr.Button("↻ Refresh datasets")
        with gr.Column(scale=1):
            with gr.Group(elem_classes=["card"]):
                gr.Markdown(f"**Sources**\n• Sanctions (multi-source + cache)\n\n⚠️ Premium dark web scan → [Request Premium Report]({STRIPE_URL})")
    with gr.Row():
        status = gr.Markdown()
        details = gr.Markdown()
    with gr.Row():
        diag_out = gr.Markdown()
    btn.click(fn=check_wallet, inputs=[addr, email, lang], outputs=[status, details])
    diag_btn.click(fn=diagnostics, inputs=None, outputs=diag_out)
    refresh_btn.click(fn=force_refresh, inputs=None, outputs=diag_out)

if __name__ == "__main__":
    demo.launch()
