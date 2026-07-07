import streamlit as st
import yfinance as yf
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
from datetime import datetime, timedelta
from openai import OpenAI
from pypdf import PdfReader
import io
import requests
import zipfile
import xml.etree.ElementTree as ET
import os
import json
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config.json")

def load_config() -> dict:
    # Streamlit Cloud Secrets 우선 적용
    cfg = {}
    try:
        cfg["openai_api_key"] = st.secrets.get("OPENAI_API_KEY", "")
        cfg["dart_api_key"]   = st.secrets.get("DART_API_KEY", "")
        cfg["smtp_sender"]    = st.secrets.get("SMTP_SENDER", "")
        cfg["smtp_password"]  = st.secrets.get("SMTP_PASSWORD", "")
        cfg["smtp_recipient"] = st.secrets.get("SMTP_RECIPIENT", "")
    except Exception:
        pass
    # 로컬 config.json으로 보완 (값이 없을 때만)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                local = json.load(f)
            for k, v in local.items():
                if not cfg.get(k):
                    cfg[k] = v
        except Exception:
            pass
    return cfg

def save_config(data: dict):
    existing = {}
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                existing = json.load(f)
        except Exception:
            pass
    existing.update(data)
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(existing, f, ensure_ascii=False)
    except Exception:
        pass  # Streamlit Cloud는 파일 쓰기 불가 → 무시

st.set_page_config(
    page_title="국내 주식 대시보드",
    page_icon="📈",
    layout="wide"
)

STOCKS = {
    "삼성전자": "005930.KS",
    "SK하이닉스": "000660.KS",
    "LG에너지솔루션": "373220.KS",
    "삼성바이오로직스": "207940.KS",
    "현대차": "005380.KS",
    "셀트리온": "068270.KS",
    "POSCO홀딩스": "005490.KS",
    "KB금융": "105560.KS",
    "신한지주": "055550.KS",
    "카카오": "035720.KS",
}

st.title("📈 국내 주식 대시보드")
st.markdown("---")

# 사이드바 설정
with st.sidebar:
    st.header("⚙️ 설정")
    period_options = {"1개월": "1mo", "3개월": "3mo", "6개월": "6mo", "1년": "1y", "2년": "2y"}
    selected_period_label = st.selectbox("조회 기간", list(period_options.keys()), index=2)
    selected_period = period_options[selected_period_label]

    selected_stocks = st.multiselect(
        "종목 선택",
        list(STOCKS.keys()),
        default=list(STOCKS.keys())[:5]
    )
    st.markdown("---")
    st.caption("데이터 출처: Yahoo Finance (yfinance)")

if not selected_stocks:
    st.warning("사이드바에서 종목을 하나 이상 선택하세요.")
    st.stop()

# 데이터 수집
@st.cache_data(ttl=300)
def fetch_stock_data(tickers: dict, period: str):
    data = {}
    for name, ticker in tickers.items():
        try:
            stock = yf.Ticker(ticker)
            hist = stock.history(period=period)
            info = stock.info
            data[name] = {"history": hist, "info": info}
        except Exception:
            data[name] = {"history": pd.DataFrame(), "info": {}}
    return data

with st.spinner("주식 데이터를 불러오는 중..."):
    filtered_tickers = {k: STOCKS[k] for k in selected_stocks}
    stock_data = fetch_stock_data(filtered_tickers, selected_period)

# 현재가 요약 카드
st.subheader("📊 현재가 요약")
cols = st.columns(min(len(selected_stocks), 5))

for i, name in enumerate(selected_stocks):
    hist = stock_data[name]["history"]
    col = cols[i % 5]
    if hist.empty:
        col.metric(name, "N/A")
        continue
    current = hist["Close"].iloc[-1]
    prev = hist["Close"].iloc[-2] if len(hist) > 1 else current
    change = current - prev
    change_pct = (change / prev) * 100
    col.metric(
        label=name,
        value=f"₩{current:,.0f}",
        delta=f"{change_pct:+.2f}%"
    )

st.markdown("---")

# 주가 차트
st.subheader("📉 주가 추이")
tab1, tab2 = st.tabs(["종목별 차트", "종목 비교 (정규화)"])

with tab1:
    selected_chart = st.selectbox("차트 종목 선택", selected_stocks)
    hist = stock_data[selected_chart]["history"]
    if not hist.empty:
        fig = go.Figure()
        fig.add_trace(go.Candlestick(
            x=hist.index,
            open=hist["Open"],
            high=hist["High"],
            low=hist["Low"],
            close=hist["Close"],
            name=selected_chart
        ))
        fig.update_layout(
            title=f"{selected_chart} 캔들스틱 차트",
            xaxis_title="날짜",
            yaxis_title="가격 (₩)",
            xaxis_rangeslider_visible=False,
            height=450
        )
        st.plotly_chart(fig, use_container_width=True)
    else:
        st.warning(f"{selected_chart} 데이터를 불러올 수 없습니다.")

with tab2:
    fig2 = go.Figure()
    for name in selected_stocks:
        hist = stock_data[name]["history"]
        if not hist.empty:
            normalized = hist["Close"] / hist["Close"].iloc[0] * 100
            fig2.add_trace(go.Scatter(
                x=hist.index,
                y=normalized,
                mode="lines",
                name=name
            ))
    fig2.update_layout(
        title="종목별 수익률 비교 (기준: 100)",
        xaxis_title="날짜",
        yaxis_title="상대 수익률",
        height=450,
        hovermode="x unified"
    )
    st.plotly_chart(fig2, use_container_width=True)

st.markdown("---")

# 거래량 차트
st.subheader("📦 거래량 분석")
vol_name = st.selectbox("거래량 종목 선택", selected_stocks, key="vol")
hist = stock_data[vol_name]["history"]
if not hist.empty:
    colors = ["red" if c >= o else "blue"
              for c, o in zip(hist["Close"], hist["Open"])]
    fig3 = go.Figure(go.Bar(
        x=hist.index,
        y=hist["Volume"],
        marker_color=colors,
        name="거래량"
    ))
    fig3.update_layout(
        title=f"{vol_name} 거래량",
        xaxis_title="날짜",
        yaxis_title="거래량",
        height=300
    )
    st.plotly_chart(fig3, use_container_width=True)

st.markdown("---")

# 전체 종목 통계 테이블
st.subheader("📋 종목별 통계")
rows = []
for name in selected_stocks:
    hist = stock_data[name]["history"]
    if hist.empty:
        continue
    close = hist["Close"]
    rows.append({
        "종목": name,
        "현재가 (₩)": f"{close.iloc[-1]:,.0f}",
        "기간 최고가 (₩)": f"{close.max():,.0f}",
        "기간 최저가 (₩)": f"{close.min():,.0f}",
        "평균가 (₩)": f"{close.mean():,.0f}",
        "기간 수익률": f"{((close.iloc[-1] / close.iloc[0]) - 1) * 100:+.2f}%",
        "변동성 (σ)": f"{close.pct_change().std() * 100:.2f}%",
    })

if rows:
    df_summary = pd.DataFrame(rows).set_index("종목")
    st.dataframe(df_summary, use_container_width=True)

st.caption(f"마지막 업데이트: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | 데이터는 5분마다 갱신됩니다.")

st.markdown("---")

# ── 기업 뉴스 섹션 ──────────────────────────────────────────────
st.subheader("📰 기업 관련 뉴스")

@st.cache_data(ttl=600)
def fetch_news(ticker: str) -> list:
    try:
        stock = yf.Ticker(ticker)
        news = stock.news or []
        results = []
        for item in news[:10]:
            content = item.get("content", {})
            title = content.get("title", "")
            summary = content.get("summary", "")
            url = content.get("canonicalUrl", {}).get("url", "")
            pub_ts = content.get("pubDate", "")
            provider = content.get("provider", {}).get("displayName", "")
            if title:
                results.append({
                    "title": title,
                    "summary": summary,
                    "url": url,
                    "published": pub_ts,
                    "provider": provider,
                })
        return results
    except Exception:
        return []

news_stock = st.selectbox("뉴스 종목 선택", selected_stocks, key="news_select")
ticker_for_news = STOCKS[news_stock]

with st.spinner(f"{news_stock} 뉴스를 불러오는 중..."):
    news_items = fetch_news(ticker_for_news)

if not news_items:
    st.info(f"{news_stock}에 대한 뉴스를 찾을 수 없습니다.")
else:
    for item in news_items:
        with st.container():
            col_text, col_meta = st.columns([4, 1])
            with col_text:
                if item["url"]:
                    st.markdown(f"**[{item['title']}]({item['url']})**")
                else:
                    st.markdown(f"**{item['title']}**")
                if item["summary"]:
                    st.caption(item["summary"])
            with col_meta:
                if item["provider"]:
                    st.caption(f"출처: {item['provider']}")
                if item["published"]:
                    try:
                        pub_dt = datetime.fromisoformat(item["published"].replace("Z", "+00:00"))
                        st.caption(pub_dt.strftime("%Y-%m-%d %H:%M"))
                    except Exception:
                        st.caption(item["published"])
            st.divider()

st.markdown("---")

# ── GPT 챗봇 섹션 ──────────────────────────────────────────────
st.subheader("🤖 AI 주식 분석 챗봇 (GPT-4o-mini)")

_cfg = load_config()

with st.sidebar:
    st.markdown("---")
    st.header("🔑 OpenAI 설정")
    openai_api_key = st.text_input(
        "OpenAI API Key",
        value=_cfg.get("openai_api_key", ""),
        type="password",
        placeholder="sk-...",
        key="openai_key_input",
    )
    if openai_api_key and openai_api_key != _cfg.get("openai_api_key", ""):
        save_config({"openai_api_key": openai_api_key})
    if openai_api_key:
        st.success("API Key 저장됨", icon="✅")
    st.markdown("---")
    st.header("🏛️ OpenDart 설정")
    dart_api_key = st.text_input(
        "OpenDart API Key",
        value=_cfg.get("dart_api_key", ""),
        type="password",
        placeholder="발급받은 키 입력",
        key="dart_key_input",
    )
    if dart_api_key and dart_api_key != _cfg.get("dart_api_key", ""):
        save_config({"dart_api_key": dart_api_key})
    if dart_api_key:
        st.success("DART Key 저장됨", icon="✅")
    st.markdown("---")
    st.header("📧 이메일 설정")
    smtp_sender = st.text_input(
        "발신 Gmail 계정",
        value=_cfg.get("smtp_sender", ""),
        placeholder="example@gmail.com",
        key="smtp_sender_input",
    )
    if smtp_sender and smtp_sender != _cfg.get("smtp_sender", ""):
        save_config({"smtp_sender": smtp_sender})
    smtp_password = st.text_input(
        "Gmail 앱 비밀번호",
        value=_cfg.get("smtp_password", ""),
        type="password",
        placeholder="앱 비밀번호 16자리",
        key="smtp_password_input",
    )
    if smtp_password and smtp_password != _cfg.get("smtp_password", ""):
        save_config({"smtp_password": smtp_password})
    smtp_recipient = st.text_input(
        "수신 이메일",
        value=_cfg.get("smtp_recipient", ""),
        placeholder="받는사람@example.com",
        key="smtp_recipient_input",
    )
    if smtp_recipient and smtp_recipient != _cfg.get("smtp_recipient", ""):
        save_config({"smtp_recipient": smtp_recipient})
    if smtp_sender and smtp_password and smtp_recipient:
        st.success("이메일 설정 완료", icon="✅")


def build_stock_context(data: dict, all_news: dict) -> str:
    lines = [f"오늘 날짜: {datetime.now().strftime('%Y-%m-%d')}"]
    lines.append("## 주가 데이터\n")
    for name, d in data.items():
        hist = d["history"]
        if hist.empty:
            lines.append(f"- {name}: 데이터 없음")
            continue
        close = hist["Close"]
        current = close.iloc[-1]
        prev = close.iloc[-2] if len(close) > 1 else current
        change_pct = (current - prev) / prev * 100
        high = close.max()
        low = close.min()
        ret = (current / close.iloc[0] - 1) * 100
        vol_avg = hist["Volume"].mean()
        lines.append(
            f"- {name}: 현재가 {current:,.0f}원 ({change_pct:+.2f}%), "
            f"기간최고 {high:,.0f}원, 기간최저 {low:,.0f}원, "
            f"기간수익률 {ret:+.2f}%, 평균거래량 {vol_avg:,.0f}"
        )

    lines.append("\n## 최신 뉴스\n")
    for name, news_list in all_news.items():
        if not news_list:
            lines.append(f"[{name}] 뉴스 없음")
            continue
        lines.append(f"[{name}]")
        for item in news_list[:5]:
            title = item.get("title", "")
            summary = item.get("summary", "")
            published = item.get("published", "")
            line = f"  - {title}"
            if published:
                try:
                    pub_dt = datetime.fromisoformat(published.replace("Z", "+00:00"))
                    line += f" ({pub_dt.strftime('%Y-%m-%d')})"
                except Exception:
                    pass
            if summary:
                line += f"\n    요약: {summary[:150]}"
            lines.append(line)

    return "\n".join(lines)


if "chat_messages" not in st.session_state:
    st.session_state.chat_messages = []

for msg in st.session_state.chat_messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])

if not openai_api_key:
    st.info("사이드바에서 OpenAI API Key를 입력하면 챗봇을 사용할 수 있습니다.")
else:
    prompt = st.chat_input("주식에 관해 무엇이든 물어보세요...")
    if prompt:
        st.session_state.chat_messages.append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)

        all_news = {name: fetch_news(STOCKS[name]) for name in selected_stocks}
        system_prompt = (
            "당신은 한국 주식 전문 AI 애널리스트입니다. "
            "아래 실시간 주가 데이터와 최신 뉴스를 바탕으로 사용자 질문에 친절하고 명확하게 답변하세요. "
            "투자 조언이 아닌 데이터 분석 및 정보 제공 역할임을 유의하세요.\n\n"
            + build_stock_context(stock_data, all_news)
        )

        with st.chat_message("assistant"):
            with st.spinner("분석 중..."):
                try:
                    client = OpenAI(api_key=openai_api_key)
                    response = client.chat.completions.create(
                        model="gpt-4o-mini",
                        messages=[
                            {"role": "system", "content": system_prompt},
                            *[
                                {"role": m["role"], "content": m["content"]}
                                for m in st.session_state.chat_messages
                            ],
                        ],
                        temperature=0.7,
                    )
                    answer = response.choices[0].message.content
                except Exception as e:
                    answer = f"오류가 발생했습니다: {e}"
                st.markdown(answer)

        st.session_state.chat_messages.append({"role": "assistant", "content": answer})

st.markdown("---")

# ── 보고서 생성 및 이메일 발송 섹션 ────────────────────────────
st.subheader("📊 주식 보고서 생성 및 이메일 발송")

def generate_report_html(stock_data: dict, all_news: dict, gpt_summary: str) -> str:
    now_str = datetime.now().strftime("%Y년 %m월 %d일 %H:%M")
    rows_html = ""
    for name, d in stock_data.items():
        hist = d["history"]
        if hist.empty:
            continue
        close = hist["Close"]
        current = close.iloc[-1]
        prev = close.iloc[-2] if len(close) > 1 else current
        change_pct = (current - prev) / prev * 100
        ret = (current / close.iloc[0] - 1) * 100
        color = "#c0392b" if change_pct >= 0 else "#2980b9"
        rows_html += f"""
        <tr>
          <td style='padding:8px 12px;font-weight:bold'>{name}</td>
          <td style='padding:8px 12px;text-align:right'>₩{current:,.0f}</td>
          <td style='padding:8px 12px;text-align:right;color:{color}'>{change_pct:+.2f}%</td>
          <td style='padding:8px 12px;text-align:right;color:{color}'>{ret:+.2f}%</td>
        </tr>"""

    news_html = ""
    for name, news_list in all_news.items():
        if not news_list:
            continue
        items_html = "".join(
            "<li style='margin:4px 0'>"
            "<a href='" + n.get("url", "#") + "' style='color:#2c3e50'>" + n["title"] + "</a>"
            "<span style='color:#999;font-size:12px'> — " + n.get("provider", "") + " " + n.get("published", "")[:10] + "</span></li>"
            for n in news_list[:3] if n.get("title")
        )
        news_html += f"<h4 style='margin:12px 0 4px'>{name}</h4><ul style='margin:0;padding-left:18px'>{items_html}</ul>"

    summary_html = f"<p style='white-space:pre-wrap'>{gpt_summary}</p>" if gpt_summary else "<p>AI 요약 없음 (OpenAI Key 미입력)</p>"

    return f"""
    <html><body style='font-family:Apple SD Gothic Neo,Malgun Gothic,sans-serif;color:#2c3e50;max-width:720px;margin:auto;padding:24px'>
      <h1 style='border-bottom:2px solid #2980b9;padding-bottom:8px'>📈 국내 주식 일일 보고서</h1>
      <p style='color:#666'>{now_str} 기준</p>
      <h2>현재가 요약</h2>
      <table style='width:100%;border-collapse:collapse;background:#f9f9f9'>
        <thead><tr style='background:#2980b9;color:#fff'>
          <th style='padding:8px 12px;text-align:left'>종목</th>
          <th style='padding:8px 12px;text-align:right'>현재가</th>
          <th style='padding:8px 12px;text-align:right'>전일 대비</th>
          <th style='padding:8px 12px;text-align:right'>기간 수익률</th>
        </tr></thead>
        <tbody>{rows_html}</tbody>
      </table>
      <h2 style='margin-top:28px'>🤖 AI 시장 분석 요약</h2>
      <div style='background:#eaf4fc;border-left:4px solid #2980b9;padding:16px;border-radius:4px'>
        {summary_html}
      </div>
      <h2 style='margin-top:28px'>📰 종목별 최신 뉴스</h2>
      {news_html}
      <hr style='margin-top:32px;border:none;border-top:1px solid #ddd'>
      <p style='color:#aaa;font-size:12px'>본 보고서는 국내 주식 대시보드에서 자동 생성된 참고 자료입니다. 투자 판단의 근거로 사용하지 마세요.</p>
    </body></html>"""


def send_email(sender: str, password: str, recipient: str, subject: str, html_body: str):
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = recipient
    msg.attach(MIMEText(html_body, "html", "utf-8"))
    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
        server.login(sender, password)
        server.sendmail(sender, recipient, msg.as_string())


email_ready = smtp_sender and smtp_password and smtp_recipient

col_send1, col_send2 = st.columns([3, 1])
with col_send1:
    report_recipient_override = st.text_input(
        "수신 이메일 (사이드바 설정과 다르게 보낼 경우)",
        placeholder=smtp_recipient if smtp_recipient else "받는사람@example.com",
        key="report_recipient",
    )
with col_send2:
    st.write("")
    st.write("")
    send_btn = st.button("📧 보고서 발송", use_container_width=True, disabled=not email_ready)

if not email_ready:
    st.info("사이드바에서 Gmail 계정, 앱 비밀번호, 수신 이메일을 모두 입력하면 발송할 수 있습니다.")

if send_btn:
    final_recipient = report_recipient_override.strip() or smtp_recipient

    with st.spinner("보고서 생성 중..."):
        all_news_report = {name: fetch_news(STOCKS[name]) for name in selected_stocks}

        gpt_summary = ""
        if openai_api_key:
            try:
                client_r = OpenAI(api_key=openai_api_key)
                ctx = build_stock_context(stock_data, all_news_report)
                resp_r = client_r.chat.completions.create(
                    model="gpt-4o-mini",
                    messages=[
                        {"role": "system", "content":
                            "당신은 한국 주식 전문 애널리스트입니다. "
                            "아래 주가 및 뉴스 데이터를 분석하여 오늘의 시장 동향을 "
                            "3~5문단으로 요약해 주세요. 투자 권유는 하지 마세요."},
                        {"role": "user", "content": ctx},
                    ],
                    temperature=0.7,
                )
                gpt_summary = resp_r.choices[0].message.content
            except Exception as e:
                gpt_summary = f"AI 요약 생성 실패: {e}"

        html_body = generate_report_html(stock_data, all_news_report, gpt_summary)

    with st.spinner(f"{final_recipient} 으로 발송 중..."):
        try:
            subject = f"[주식 보고서] {datetime.now().strftime('%Y-%m-%d')} 국내 주요 종목 동향"
            send_email(smtp_sender, smtp_password, final_recipient, subject, html_body)
            st.success(f"✅ 보고서를 **{final_recipient}** 로 발송했습니다!")
        except smtplib.SMTPAuthenticationError:
            st.error("❌ 인증 실패: Gmail 앱 비밀번호를 확인하세요. (일반 비밀번호가 아닌 앱 비밀번호 필요)")
        except Exception as e:
            st.error(f"❌ 발송 실패: {e}")

st.markdown("---")

# ── OpenDart 공시 섹션 ─────────────────────────────────────────
st.subheader("🏛️ 기업 공시 정보 (OpenDart)")

CORP_CODE_CSV = os.path.join(os.path.dirname(__file__), "corpcode.csv")

@st.cache_data(ttl=86400)
def load_corp_codes(api_key: str) -> pd.DataFrame:
    """corpcode.csv 우선 사용, 없으면 OpenDart API에서 다운로드"""
    if os.path.exists(CORP_CODE_CSV):
        df = pd.read_csv(CORP_CODE_CSV, dtype=str)
        df.columns = [c.strip().lower() for c in df.columns]
        return df

    url = f"https://opendart.fss.or.kr/api/corpCode.xml?crtfc_key={api_key}"
    resp = requests.get(url, timeout=30)
    resp.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        xml_name = [n for n in zf.namelist() if n.lower().endswith(".xml")][0]
        xml_data = zf.read(xml_name)
    root = ET.fromstring(xml_data)
    rows = []
    for item in root.findall("list"):
        rows.append({
            "corp_code": item.findtext("corp_code", "").strip(),
            "corp_name": item.findtext("corp_name", "").strip(),
            "stock_code": item.findtext("stock_code", "").strip(),
            "modify_date": item.findtext("modify_date", "").strip(),
        })
    df = pd.DataFrame(rows)
    df.to_csv(CORP_CODE_CSV, index=False, encoding="utf-8-sig")
    return df


@st.cache_data(ttl=600)
def fetch_dart_disclosures(corp_code: str, api_key: str, bgn_de: str, end_de: str, pblntf_ty: str) -> list:
    url = "https://opendart.fss.or.kr/api/list.json"
    params = {
        "crtfc_key": api_key,
        "corp_code": corp_code,
        "bgn_de": bgn_de,
        "end_de": end_de,
        "pblntf_ty": pblntf_ty,
        "page_no": 1,
        "page_count": 20,
    }
    resp = requests.get(url, params=params, timeout=15)
    resp.raise_for_status()
    data = resp.json()
    if data.get("status") != "000":
        return []
    return data.get("list", [])


if not dart_api_key:
    st.info("사이드바에서 OpenDart API Key를 입력하면 공시 정보를 조회할 수 있습니다.")
else:
    dart_col1, dart_col2, dart_col3 = st.columns([2, 2, 2])
    with dart_col1:
        dart_stock = st.selectbox("공시 조회 종목", selected_stocks, key="dart_stock")
    with dart_col2:
        pblntf_options = {
            "전체": "A",
            "정기공시": "A",
            "주요사항보고": "B",
            "발행공시": "C",
            "지분공시": "D",
            "기타공시": "E",
            "외부감사관련": "F",
            "펀드공시": "G",
            "자산유동화": "H",
            "거래소공시": "I",
            "공정위공시": "J",
        }
        pblntf_label = st.selectbox("공시 유형", list(pblntf_options.keys()), key="dart_type")
        pblntf_ty = pblntf_options[pblntf_label]
    with dart_col3:
        period_map = {"1개월": 30, "3개월": 90, "6개월": 180, "1년": 365}
        dart_period = st.selectbox("조회 기간", list(period_map.keys()), index=1, key="dart_period")
        days = period_map[dart_period]
        bgn_de = (datetime.now() - timedelta(days=days)).strftime("%Y%m%d")
        end_de = datetime.now().strftime("%Y%m%d")

    with st.spinner("corp_code 로드 중..."):
        try:
            corp_df = load_corp_codes(dart_api_key)
        except Exception as e:
            st.error(f"corp_code 로드 실패: {e}")
            corp_df = pd.DataFrame()

    if not corp_df.empty:
        stock_code_6 = STOCKS[dart_stock].replace(".KS", "").replace(".KQ", "")
        matched = corp_df[corp_df["stock_code"] == stock_code_6]

        if matched.empty:
            st.warning(f"{dart_stock}의 corp_code를 찾을 수 없습니다. (stock_code: {stock_code_6})")
        else:
            corp_code_val = matched.iloc[0]["corp_code"]
            st.caption(f"corp_code: `{corp_code_val}` | 조회 기간: {bgn_de} ~ {end_de}")

            with st.spinner(f"{dart_stock} 공시 목록 조회 중..."):
                try:
                    disclosures = fetch_dart_disclosures(corp_code_val, dart_api_key, bgn_de, end_de, pblntf_ty)
                except Exception as e:
                    st.error(f"공시 조회 실패: {e}")
                    disclosures = []

            if not disclosures:
                st.info("해당 기간에 공시 내역이 없습니다.")
            else:
                st.success(f"총 {len(disclosures)}건의 공시를 불러왔습니다.")
                for item in disclosures:
                    rcept_no = item.get("rcept_no", "")
                    report_nm = item.get("report_nm", "")
                    rcept_dt = item.get("rcept_dt", "")
                    flr_nm = item.get("flr_nm", "")
                    dart_url = f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcept_no}"

                    try:
                        rcept_dt_fmt = datetime.strptime(rcept_dt, "%Y%m%d").strftime("%Y-%m-%d")
                    except Exception:
                        rcept_dt_fmt = rcept_dt

                    col_r, col_m = st.columns([5, 1])
                    with col_r:
                        st.markdown(f"**[{report_nm}]({dart_url})**")
                        st.caption(f"제출인: {flr_nm}")
                    with col_m:
                        st.caption(rcept_dt_fmt)
                    st.divider()

st.markdown("---")

# ── PDF 문서 분석 섹션 ──────────────────────────────────────────
st.subheader("📄 PDF 문서 기반 Q&A")

def extract_pdf_text(file) -> tuple[str, str]:
    """Returns (extracted_text, error_message). error_message is empty on success."""
    try:
        file.seek(0)
        raw = file.read()
        if not raw:
            return "", "파일 내용이 비어 있습니다."
        reader = PdfReader(io.BytesIO(raw))
        pages = []
        for page in reader.pages:
            text = page.extract_text()
            if text:
                pages.append(text)
        result = "\n\n".join(pages)
        if not result.strip():
            return "", "텍스트를 추출할 수 없습니다. 스캔된 이미지 PDF이거나 텍스트가 없는 파일입니다."
        return result, ""
    except Exception as e:
        return "", f"PDF 파싱 오류: {e}"

uploaded_pdf = st.file_uploader("PDF 파일을 업로드하세요 (최대 200MB)", type=["pdf"])

if uploaded_pdf:
    if "pdf_name" not in st.session_state or st.session_state.pdf_name != uploaded_pdf.name:
        with st.spinner("PDF 텍스트 추출 중..."):
            extracted, err = extract_pdf_text(uploaded_pdf)
            if err:
                st.error(err)
                st.stop()
            st.session_state.pdf_text = extracted
            st.session_state.pdf_name = uploaded_pdf.name
            st.session_state.pdf_messages = []

    st.success(f"**{uploaded_pdf.name}** 업로드 완료 — {len(st.session_state.pdf_text):,}자 추출됨")

    if "pdf_messages" not in st.session_state:
        st.session_state.pdf_messages = []

    for msg in st.session_state.pdf_messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])

    if not openai_api_key:
        st.info("사이드바에서 OpenAI API Key를 입력하면 PDF 질문 기능을 사용할 수 있습니다.")
    else:
        pdf_prompt = st.chat_input("PDF 내용에 대해 질문하세요...", key="pdf_chat")
        if pdf_prompt:
            st.session_state.pdf_messages.append({"role": "user", "content": pdf_prompt})
            with st.chat_message("user"):
                st.markdown(pdf_prompt)

            MAX_CHARS = 12000
            pdf_context = st.session_state.pdf_text[:MAX_CHARS]
            if len(st.session_state.pdf_text) > MAX_CHARS:
                pdf_context += "\n\n[문서가 길어 일부만 포함됨]"

            pdf_system = (
                "당신은 문서 분석 전문 AI입니다. "
                "아래 PDF 문서 내용을 바탕으로 사용자 질문에 정확하고 친절하게 답변하세요. "
                "문서에 없는 내용은 '문서에서 확인되지 않습니다'라고 답변하세요.\n\n"
                f"[문서 내용]\n{pdf_context}"
            )

            with st.chat_message("assistant"):
                with st.spinner("분석 중..."):
                    try:
                        client = OpenAI(api_key=openai_api_key)
                        response = client.chat.completions.create(
                            model="gpt-4o-mini",
                            messages=[
                                {"role": "system", "content": pdf_system},
                                *[{"role": m["role"], "content": m["content"]}
                                  for m in st.session_state.pdf_messages],
                            ],
                            temperature=0.3,
                        )
                        pdf_answer = response.choices[0].message.content
                    except Exception as e:
                        pdf_answer = f"오류가 발생했습니다: {e}"
                    st.markdown(pdf_answer)

            st.session_state.pdf_messages.append({"role": "assistant", "content": pdf_answer})
else:
    st.info("PDF 파일을 업로드하면 문서 내용을 기반으로 질문할 수 있습니다.")
