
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
# Sanctions Loader
# ========================
def load_sanctions_addresses():
    url = "https://raw.githubusercontent.com/whalerdao/sanctions-crypto-addresses/main/latest/all_addresses.txt"
    try:
        resp = requests.get(url, timeout=15)
        resp.raise_for_status()
        lines = []
        for ln in resp.text.splitlines():
            if not ln.strip():
                continue
            # ETH:0xabc123 → 0xabc123
            parts = ln.strip().split(":")
            addr = parts[-1]
            lines.append(addr)
        return set(lines)
    except Exception as e:
        print("Sanctions list load failed:", e)
        return set()

SANCTIONS_SET = load_sanctions_addresses()

def is_sanctioned(addr: str) -> bool:
    return addr in SANCTIONS_SET or addr.lower() in SANCTIONS_SET

# ========================
# Source checkers
# ========================
def check_cryptoscamdb(addr: str):
    try:
        url = f"https://api.cryptoscamdb.org/v1/address/{addr}"
        r = requests.get(url, timeout=10)
        if r.status_code == 200:
            j = r.json()
            if j.get("success") and j.get("result"):
                cats = list({item.get('category', 'listed') for item in j.get('result', [])})
                return {"source": "CryptoScamDB", "categories": cats}
    except:
        pass
    return None

def check_bitcoinabuse(addr: str):
    if not BITCOINABUSE_API_KEY:
        return None
    try:
        url = f"https://www.bitcoinabuse.com/api/reports/check?address={addr}&api_token={BITCOINABUSE_API_KEY}"
        r = requests.get(url, timeout=10)
        if r.status_code == 200:
            j = r.json()
            count = j.get("count", 0)
            if count and count > 0:
                return {"source": "BitcoinAbuse", "reports": count}
    except:
        pass
    return None

def check_etherscan_activity(addr: str):
    if not ETHERSCAN_API_KEY:
        return None
    try:
        url = ("https://api.etherscan.io/api?module=account&action=txlist"
               f"&address={addr}&startblock=0&endblock=99999999&sort=desc&apikey={ETHERSCAN_API_KEY}")
        r = requests.get(url, timeout=12)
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
        r = requests.get(url, timeout=10)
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
        r = requests.get(url, timeout=10)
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
        r = requests.get(url, timeout=10)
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
        findings.append({"type": "sanctions", "source": "OFAC/EU/UN"})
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

    bc = check_blockchair(addr, "bitcoin")
    if bc:
        findings.append(bc)
        risk_score += 10

    sol = check_solscan(addr)
    if sol:
        findings.append(sol)
        risk_score += 5

    trn = check_tronscan(addr)
    if trn:
        findings.append(trn)
        risk_score += 5

    if risk_score >= 70:
        return risk_score, "HIGH", "🔴", findings
    elif risk_score >= 30:
        return risk_score, "MEDIUM", "🟠", findings
    else:
        return risk_score, "LOW", "🟢", findings

# ========================
# Main check function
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

    details = [f"**Address**: {addr}"]
    for f in findings:
        details.append(str(f))

    footer = lang["foot"](STRIPE_URL)
    return header, "\n".join(details) + "\n\n" + footer

# ========================
# Gradio UI
# ========================
custom_css = """
.gradio-container {font-family: 'Inter', sans-serif; background-color: #0b0f15; color: #e6edf3;}
h1, h2, h3 {color: #00ff88; text-align: center;}
label {font-weight: bold;}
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
        with gr.Column(scale=1):
            with gr.Group(elem_classes=["card"]):
                gr.Markdown(f"**Sources**\n• Sanctions (OFAC/EU/UN)\n• CryptoScamDB\n• BitcoinAbuse\n• Etherscan (ETH)\n• Blockchair (BTC)\n• Solscan (SOL)\n• Tronscan (TRX)\n\n⚠️ Premium dark web scan → [Request Premium Report]({STRIPE_URL})")
    with gr.Row():
        status = gr.Markdown()
        details = gr.Markdown()

    btn.click(fn=check_wallet, inputs=[addr, email, lang], outputs=[status, details])

if __name__ == "__main__":
    demo.launch()
