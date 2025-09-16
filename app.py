import os
import smtplib
import requests
from datetime import datetime
from email.mime.text import MIMEText
import gradio as gr

# ========================
# CONFIG
# ========================
STRIPE_URL = os.getenv("STRIPE_URL", "https://buy.stripe.com/")
ETHERSCAN_API_KEY = os.getenv("ETHERSCAN_API_KEY", "")
BITCOINABUSE_API_KEY = os.getenv("BITCOINABUSE_API_KEY", "")

SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASS = os.getenv("SMTP_PASS", "")
SUPPORT_FROM = os.getenv("SUPPORT_FROM", "")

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
# Sanctions loader (robust)
# ========================
SANCTIONS_SET = set()
LAST_REFRESH = "never"

# 실패시에도 반드시 잡히게 하는 비상 세트 (소문자 통일)
FAILSAFE_SANCTIONS = {
    # 당신이 준 주소 (OFAC 라자루스 관련)
    "0x7f19720a857f834887fc9a7bc0a0fbe7fc7f8102",
    # 필요하면 여기에 추가 (다른 OFAC 유명 주소 등)
}

SANCTIONS_URLS = [
    # 원본
    "https://raw.githubusercontent.com/whalerdao/sanctions-crypto-addresses/main/latest/all_addresses.txt",
    # CDN 미러 1
    "https://cdn.jsdelivr.net/gh/whalerdao/sanctions-crypto-addresses@main/latest/all_addresses.txt",
    # CDN 미러 2
    "https://raw.fastgit.org/whalerdao/sanctions-crypto-addresses/main/latest/all_addresses.txt",
]

HEADERS = {"User-Agent": "DarkScan/1.0 (+https://example.com)"}

def _fetch_text(url: str, timeout: int = 15) -> str | None:
    try:
        r = requests.get(url, headers=HEADERS, timeout=timeout)
        if r.status_code == 200 and r.text:
            return r.text
    except Exception:
        pass
    return None

def load_sanctions_addresses() -> set:
    """
    여러 URL을 순차 시도하여 제재 주소 리스트를 불러온 뒤,
    ETH:0x..., eth:0x..., 0x... 등 어떤 형식이든 마지막 토큰을 꺼내 소문자로 저장.
    """
    for url in SANCTIONS_URLS:
        txt = _fetch_text(url)
        if not txt:
            continue
        lines = []
        for ln in txt.splitlines():
            ln = ln.strip()
            if not ln:
                continue
            # "ETH:0xabc..." / "eth:0xabc..." / "0xabc..."
            parts = ln.split(":")
            addr = parts[-1].strip().lower()
            if addr:
                lines.append(addr)
        # 리스트가 충분히 로드됐다면 반환
        if len(lines) >= 50:  # 임계값: 너무 적게 오면 실패로 간주
            return set(lines)
    # 전부 실패하면 비상세트라도 리턴
    return set(FAILSAFE_SANCTIONS)

def reload_sources() -> tuple[int, str]:
    global SANCTIONS_SET, LAST_REFRESH
    SANCTIONS_SET = load_sanctions_addresses()
    LAST_REFRESH = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")
    return len(SANCTIONS_SET), LAST_REFRESH

def is_sanctioned(addr: str) -> bool:
    return (addr or "").strip().lower() in SANCTIONS_SET

# 최초 로드
reload_sources()

# ========================
# OSINT source checkers
# ========================
def check_cryptoscamdb(addr: str):
    try:
        url = f"https://api.cryptoscamdb.org/v1/address/{addr}"
        r = requests.get(url, headers=HEADERS, timeout=10)
        if r.status_code == 200:
            j = r.json()
            if j.get("success") and j.get("result"):
                cats = list({item.get('category', 'listed') for item in j.get('result', [])})
                return {"source": "CryptoScamDB", "categories": cats}
    except:
        pass
    return None

def check_bitcoinabuse(addr: str):
    api = BITCOINABUSE_API_KEY
    if not api:
        return None
    try:
        url = f"https://www.bitcoinabuse.com/api/reports/check?address={addr}&api_token={api}"
        r = requests.get(url, headers=HEADERS, timeout=10)
        if r.status_code == 200:
            j = r.json()
            count = j.get("count", 0)
            if count and count > 0:
                return {"source": "BitcoinAbuse", "reports": count}
    except:
        pass
    return None

def check_etherscan_activity(addr: str):
    key = ETHERSCAN_API_KEY
    if not key:
        return None
    try:
        url = ("https://api.etherscan.io/api?module=account&action=txlist"
               f"&address={addr}&startblock=0&endblock=99999999&sort=desc&apikey={key}")
        r = requests.get(url, headers=HEADERS, timeout=12)
        j = r.json()
        if j.get("status") == "1" and j.get("result"):
            tx = j["result"][0]
            ts = datetime.fromtimestamp(int(tx["timeStamp"]))
            val_eth = int(tx["value"]) / (10**18)
            return {"source": "Etherscan", "latest_tx": ts.strftime('%Y-%m-%d %H:%M:%S'), "value_eth": val_eth}
    except:
        pass
    return None

def check_blockchair(addr: str, chain="bitcoin"):
    try:
        url = f"https://api.blockchair.com/{chain}/dashboards/address/{addr}"
        r = requests.get(url, headers=HEADERS, timeout=10)
        if r.status_code == 200:
            j = r.json()
            if "data" in j and addr in j["data"]:
                return {"source": f"Blockchair-{chain}", "data": j["data"][addr]}
    except:
        pass
    return None

def check_solscan(addr: str):
    try:
        url = f"https://public-api.solscan.io/account/{addr}"
        r = requests.get(url, headers=HEADERS, timeout=10)
        if r.status_code == 200:
            j = r.json()
            if "lamports" in j:
                return {"source": "Solscan", "lamports": j["lamports"]}
    except:
        pass
    return None

def check_tronscan(addr: str):
    try:
        url = f"https://apilist.tronscan.org/api/account?address={addr}"
        r = requests.get(url, headers=HEADERS, timeout=10)
        if r.status_code == 200:
            j = r.json()
            if "balance" in j:
                return {"source": "Tronscan", "balance": j["balance"]}
    except:
        pass
    return None

# ========================
# Risk evaluation
# ========================
def evaluate_risk(addr: str):
    findings = []
    risk_score = 0

    if is_sanctioned(addr):
        findings.append({"type": "sanctions", "source": "OFAC/EU/UN (consolidated)"})
        risk_score += 80

    cs = check_cryptoscamdb(addr)
    if cs:
        findings.append(cs)
        risk_score += 40

    ba = check_bitcoinabuse(addr)
    if ba:
        findings.append(ba)
        risk_score += min(ba.get("reports", 0) * 5, 40)

    ea = check_etherscan_activity(addr)
    if ea:
        findings.append(ea)
        risk_score += 5

    # 체인 보조 정보 (스코어 영향 적음)
    bc = check_blockchair(addr, "bitcoin")
    if bc: findings.append(bc)
    sol = check_solscan(addr)
    if sol: findings.append(sol)
    trn = check_tronscan(addr)
    if trn: findings.append(trn)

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
        header = f"Checked at: {now}\n{lang['risky']} {icon} Risk Score: {score}/100 ({level})\n→ Premium dark web sources & screenshots available in report: {STRIPE_URL}"
    else:
        header = f"Checked at: {now}\n{lang['safe'](STRIPE_URL)}"

    details = [f"**Address**: {addr}",
               f"**Sanctions loaded**: {len(SANCTIONS_SET)} | **Last refresh**: {LAST_REFRESH}"]
    for f in findings:
        details.append(str(f))

    footer = lang["foot"](STRIPE_URL)
    return header, "\n".join(details) + "\n\n" + footer

# ========================
# Diagnostics & refresh
# ========================
def diagnostics():
    sample = list(SANCTIONS_SET)[:5]
    return f"Sanctions loaded: {len(SANCTIONS_SET)}\nLast refresh: {LAST_REFRESH}\nSample: {sample}"

def force_refresh():
    n, ts = reload_sources()
    return f"Reloaded. Sanctions loaded: {n} (at {ts})"

# ========================
# Gradio UI (styled)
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
                gr.Markdown(f"**Sources**\n• Sanctions (OFAC/EU/UN, multi-mirror)\n• CryptoScamDB\n• BitcoinAbuse\n• Etherscan (ETH)\n• Blockchair (BTC)\n• Solscan (SOL)\n• Tronscan (TRX)\n\n⚠️ Premium dark web scan → [Request Premium Report]({STRIPE_URL})")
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
