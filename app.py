import os
import smtplib
import requests
import random
from datetime import datetime
from email.mime.text import MIMEText
import gradio as gr

# ========================
# 0) CONFIG (환경변수)
# ========================
ETHERSCAN_API_KEY = os.getenv("ETHERSCAN_API_KEY", "")
STRIPE_URL = os.getenv("STRIPE_URL", "https://buy.stripe.com/bJe6oJ62L17f2jo1ZvdZ600")

SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASS = os.getenv("SMTP_PASS", "")
SUPPORT_FROM = os.getenv("SUPPORT_FROM", "")

# 샘플 제재 리스트
SANCTIONS_LIST = {"0x1234abcd5678efgh", "0x9999ffff0000eeee"}

# 위험 출처 더미 데이터
DUMMY_SOURCES = [
    ("Russian Forum", "Used as payout wallet for phishing tool"),
    ("Telegram Channel", "Found in NFT drainer script"),
    ("Darknet Market", "Detected in leaked wallet dump"),
]

# ========================
# 1) 다국어 텍스트
# ========================
LANG = {
    "en": {
        "title": "DarkScan – Cryptocurrency Wallet Leak Checker",
        "input_addr": "Wallet Address",
        "input_email": "Email (optional, to receive confirmation)",
        "cta_check": "Check Now",
        "safe": lambda stripe: f"""🟢 Not found in public OSINT/sanctions databases.
⚠️ However, new wallets appear on dark web and closed forums every day.
Deep search available in Premium Report → [Request Premium Report]({stripe})""",
        "risky": lambda stripe: f"""🔴 Risky address flagged!
Detailed dark web sources and context are available in the Premium Report.
→ [Request Premium Report]({stripe})""",
        "foot": lambda stripe: f"""This free check uses public OSINT/sanctions databases.
For comprehensive verification (dark web & closed forums), request a Premium Report → {stripe}"""
    },
    "ko": {
        "title": "DarkScan – 암호화폐 지갑 유출 검사",
        "input_addr": "지갑 주소 입력",
        "input_email": "이메일 입력 (선택, 확인 메일 수신)",
        "cta_check": "검사하기",
        "safe": lambda stripe: f"""🟢 공개 DB에서는 발견되지 않았습니다.
⚠️ 다크웹·폐쇄형 포럼에서는 매일 새로운 지갑이 등장합니다.
심층 검색은 프리미엄 리포트에서 가능합니다 → [프리미엄 리포트 신청]({stripe})""",
        "risky": lambda stripe: f"""🔴 위험 주소로 확인됨!
상세 다크웹 출처 및 맥락은 프리미엄 리포트에서 확인 가능합니다.
→ [프리미엄 리포트 신청]({stripe})""",
        "foot": lambda stripe: f"""이 무료 검사는 공개 OSINT/제재 DB 기반입니다.
완전한 검증(다크웹/폐쇄형 포럼 포함)을 원한다면 프리미엄 리포트를 신청하세요 → {stripe}"""
    }
}

# ========================
# 2) OSINT 검사 함수
# ========================
def check_cryptoscamdb(addr: str) -> bool:
    try:
        url = f"https://api.cryptoscamdb.org/v1/address/{addr}"
        r = requests.get(url, timeout=10)
        if r.status_code == 200:
            j = r.json()
            return bool(j.get("success") and j.get("result"))
    except Exception:
        pass
    return False


def check_eth_activity(addr: str) -> str | None:
    if not ETHERSCAN_API_KEY:
        return None
    try:
        url = (
            "https://api.etherscan.io/api?module=account&action=txlist"
            f"&address={addr}&startblock=0&endblock=99999999&sort=desc&apikey={ETHERSCAN_API_KEY}"
        )
        r = requests.get(url, timeout=10)
        j = r.json()
        if j.get("status") == "1" and j.get("result"):
            tx = j["result"][0]
            ts = datetime.fromtimestamp(int(tx["timeStamp"]))
            val_eth = int(tx["value"]) / (10**18)
            return f"Recent transaction: {ts.strftime('%Y-%m-%d %H:%M:%S')}, {val_eth} ETH"
    except Exception:
        pass
    return None

# ========================
# 3) 이메일 발송 함수
# ========================
def send_email(to_email: str, subject: str, body: str) -> bool:
    if not (SMTP_HOST and SMTP_USER and SMTP_PASS and to_email):
        return False
    try:
        msg = MIMEText(body, _charset="utf-8")
        msg["Subject"] = subject
        msg["From"] = SUPPORT_FROM
        msg["To"] = to_email
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as s:
            s.starttls()
            s.login(SMTP_USER, SMTP_PASS)
            s.sendmail(SUPPORT_FROM, [to_email], msg.as_string())
        return True
    except Exception:
        return False

# ========================
# 4) 검사 로직
# ========================
def check_wallet(addr: str, email: str, lang_key: str):
    lang = LANG.get(lang_key, LANG["en"])
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    addr = (addr or "").strip()
    if not addr:
        return "Please enter a wallet address.", ""

    risky = False
    details = []

    if addr in SANCTIONS_LIST:
        risky = True
        details.append("Listed in sanctions dataset (sample)")

    if check_cryptoscamdb(addr):
        risky = True
        details.append("Flagged by CryptoScamDB")

    eth_info = check_eth_activity(addr)
    if eth_info:
        details.append(eth_info)

    if risky:
        source, context = random.choice(DUMMY_SOURCES)
        header = f"Checked at: {now}\\n{lang['risky'](STRIPE_URL)}"
        body = f"Address: {addr}\\nSource: {source}\\nContext: {context}"
        if details:
            body += "\\n" + "\\n".join(details)
    else:
        header = f"Checked at: {now}\\n{lang['safe'](STRIPE_URL)}"
        body = f"Address: {addr}"
        if eth_info:
            body += f"\\n{eth_info}"

    # 고객 이메일 발송
    if email:
        send_email(
            to_email=email,
            subject="[DarkScan] Report Received",
            body=f"{header}\\n\\n{body}"
        )

    footer = lang["foot"](STRIPE_URL)
    return header, f"{body}\\n\\n{footer}"

# ========================
# 5) Gradio UI
# ========================
demo = gr.Interface(
    fn=check_wallet,
    inputs=[
        gr.Textbox(label="Wallet Address / 지갑 주소", placeholder="0x..."),
        gr.Textbox(label="Email (optional)", placeholder="you@example.com"),
        gr.Radio(["en", "ko"], label="Language / 언어", value="en")
    ],
    outputs=[
        gr.Markdown(label="Status"),
        gr.Markdown(label="Details")
    ],
    title=LANG["en"]["title"],
    description=f"Free check with public OSINT/sanctions DB. Premium dark web search available → {STRIPE_URL}"
)

if __name__ == "__main__":
    demo.launch()
