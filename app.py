from io import BytesIO
import json
import re
import time
from xml.sax.saxutils import escape

import psutil
import requests
import streamlit as st
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

OLLAMA_URL = "http://localhost:11434/api/generate"
MODEL_NAME = "qwen2.5:1.5b"

SYSTEM_PROMPT = """You are a ticket generator for a college campus (labs, hostels, network, maintenance).
Return valid JSON only with these exact keys:
{
  "category": "Electrical | Plumbing | Network | Lab Equipment | Other",
  "priority": "Low | Medium | High",
  "location": "string",
  "summary": "one-line summary",
  "action_items": ["step 1", "step 2"]
}
"""


def parse_json_safely(raw_text: str) -> dict:
    try:
        return json.loads(raw_text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", raw_text, re.DOTALL)
        if match:
            return json.loads(match.group(0))
        raise


def create_ticket_pdf(ticket: dict) -> bytes:
    pdf_buffer = BytesIO()
    document = SimpleDocTemplate(
        pdf_buffer,
        pagesize=letter,
        rightMargin=inch,
        leftMargin=inch,
        topMargin=inch,
        bottomMargin=inch,
    )
    styles = getSampleStyleSheet()
    content = [Paragraph("Structured Ticket", styles["Title"]), Spacer(1, 12)]

    for label in ("category", "priority", "location", "summary"):
        value = escape(str(ticket.get(label, "")))
        content.append(Paragraph(f"<b>{label.replace('_', ' ').title()}:</b> {value}", styles["BodyText"]))
        content.append(Spacer(1, 6))

    content.append(Paragraph("Action Items", styles["Heading2"]))
    action_items = ticket.get("action_items", [])
    for index, item in enumerate(action_items, start=1):
        content.append(Paragraph(f"{index}. {escape(str(item))}", styles["BodyText"]))
        content.append(Spacer(1, 4))

    document.build(content)
    return pdf_buffer.getvalue()


def generate_ticket(messy_text: str):
    process = psutil.Process()
    ram_before = process.memory_info().rss / (1024 * 1024)
    start = time.perf_counter()

    payload = {
        "model": MODEL_NAME,
        "system": SYSTEM_PROMPT,
        "prompt": messy_text,
        "format": "json",
        "stream": False,
        "options": {
            "temperature": 0.1,
            "num_ctx": 2048,
        },
    }

    resp = requests.post(OLLAMA_URL, json=payload, timeout=120)
    resp.raise_for_status()
    data = resp.json()

    elapsed = round(time.perf_counter() - start, 2)
    ram_after = process.memory_info().rss / (1024 * 1024)

    eval_count = data.get("eval_count", 0)
    eval_sec = data.get("eval_duration", 1) / 1e9
    tok_per_sec = round(eval_count / eval_sec, 2) if eval_sec > 0 else 0.0

    ticket = parse_json_safely(data.get("response", ""))
    metrics = {
        "latency_sec": elapsed,
        "tokens_per_sec": tok_per_sec,
        "app_ram_mb": round(ram_after, 1),
        "ram_delta_mb": round(ram_after - ram_before, 1),
    }
    return ticket, metrics


st.set_page_config(page_title="Offline Ticket Generator", layout="centered")
st.title("Offline Structured Ticket Generator")
st.caption("Runs locally on CPU with Ollama • No internet required after model download")

samples = [
    "projector not working in room 302 and ac leaking water near switchboard, class starts in 15 mins",
    "hostel block B 2nd floor washroom tap broken and water logging in corridor",
    "lab 4 systems not getting internet and wifi keeps dropping on laptops",
    "oscilloscope on bench 3 has a blown fuse and smells burnt",
]

choice = st.selectbox("Quick sample input (optional):", ["Custom input"] + samples)
default_text = "" if choice == "Custom input" else choice
user_input = st.text_area("Enter messy issue description:", value=default_text, height=110)

if st.button("Generate Ticket"):
    if not user_input.strip():
        st.warning("Please enter an issue description first.")
    else:
        with st.spinner("Generating ticket locally on CPU..."):
            try:
                ticket, metrics = generate_ticket(user_input.strip())
                st.subheader("Structured Ticket")
                st.json(ticket)
                st.download_button(
                    "Download ticket as PDF",
                    data=create_ticket_pdf(ticket),
                    file_name="ticket.pdf",
                    mime="application/pdf",
                )

                st.subheader("Local CPU & Memory Metrics")
                c1, c2, c3 = st.columns(3)
                c1.metric("Latency", f"{metrics['latency_sec']} s")
                c2.metric("Speed", f"{metrics['tokens_per_sec']} tok/s")
                c3.metric("App RAM", f"{metrics['app_ram_mb']} MB")
            except Exception as exc:
                st.error(f"Failed to generate ticket: {exc}")
