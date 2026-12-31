"""Perfect Store conversational workspace. Run with streamlit run gui/app.py."""
import sys
from pathlib import Path
from uuid import uuid4

import streamlit as st
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

from gui import conversations as chats, results
from workbench.server import artifacts, copilot

st.set_page_config(page_title="Perfect Store · Chat", page_icon=":material/storefront:",
                   layout="centered", initial_sidebar_state="expanded")
st.html(Path(__file__).with_name("chat.css"))
state = st.session_state
state.setdefault("current", None)


@st.cache_data
def datasets(signature):
    return [entry["name"] for entry in artifacts.scan_inbox() if entry["kind"] == "dataset"]


def switch(chat_id=None):
    state.current = chat_id


def last_result(messages):
    return next((m for m in reversed(messages) if m.get("run")), None)


def archive_message(folder):
    files = {}
    for key, pattern in [("pptx", "*.pptx"), ("excel", "segment_report*.xlsx"),
                         ("msl", "MSL*.xlsx"), ("priority_excel", "priority_report*.xlsx"),
                         ("space_allocation", "Space_Allocation*.xlsx")]:
        matches = sorted(folder.glob(pattern))
        if matches:
            files[key] = matches[-1].name
    return dict(role="ai", text="Saved analysis", run=folder.name, task="full", files=files)


@st.dialog("Report library", width="large")
def library():
    folders = artifacts.list_runs()
    if not folders:
        st.caption("Reports will appear here after your first run.")
        return
    folder = st.selectbox("Run", folders, format_func=lambda p: artifacts.run_label(p.name))
    results.render(archive_message(folder), "archive_" + folder.name)
    with st.expander("All files", on_change="rerun") as extra:
        if extra.open:
            for paths in artifacts.scan_artifacts(folder).values():
                for path in paths:
                    results.download(path, path.name, "file_" + str(path))


def submit(prompt, chat):
    prompt = prompt.strip()
    if not prompt:
        return
    task = chats.intent(prompt)
    previous = last_result(chat["messages"])
    chat["messages"].append(dict(role="user", text=prompt))
    if task == "view" and previous:
        reply = archive_message(artifacts.OUTPUTS_DIR / previous["run"])
        reply.update(task="segmentation", text="Here are the saved segment results.")
    elif task == "msl" and previous and "msl" in previous["files"] and any(
            word in prompt.lower() for word in ("show", "view", "display", "download")):
        reply = dict(previous, task="msl", text="Here is the saved must-stock list.")
    elif task == "ask":
        context = list(chat["messages"])
        sku_question = any(word in prompt.lower() for word in ("sku", "stock", "msl", "assortment"))
        if previous and previous["files"].get("msl") and sku_question:
            workbook = artifacts.OUTPUTS_DIR / previous["run"] / previous["files"]["msl"]
            if workbook.is_file():
                try:
                    groups = results.selections(workbook, workbook.stat().st_mtime_ns)
                except Exception:
                    st.error("I couldn't read the must-stock workbook for this chat.")
                    return
                lists = [f"{name}: {', '.join(rows['SKU'].astype(str))}" for name, rows in groups.items()]
                context.insert(-1, dict(role="ai", text="Selected must-stock SKUs\n" + "\n".join(lists)))
        with st.spinner("Reviewing your question…"):
            answer = copilot.answer(context, previous["run"] if previous else None)
        reply = dict(role="ai", text=answer["text"])
    else:
        if not chat["source"]:
            st.error("Add a store dataset to inbox and refresh the page.")
            return
        prior_csv = None
        if task == "msl" and previous:
            prior_csv = next((artifacts.OUTPUTS_DIR / previous["run"]).glob("all_segments*.csv"), None)
            if prior_csv is None:
                st.error("The saved segment CSV is missing. Run segmentation again to rebuild it.")
                return
        if not chats.start(chat, "segmentation" if task == "view" else task, prior_csv):
            st.warning("A run is already active. Wait for it to finish before starting another.")
            return
        state.current = chat["id"]
        st.rerun()
    chat["messages"].append(reply)
    chats.save(chat)
    state.current = chat["id"]
    st.rerun()


@st.fragment(run_every=1.5)
def progress(job):
    if job.finished.is_set():
        st.rerun()
    for event in job.drain():
        if event["kind"] == "step":
            state.stage = event["name"]
        elif event["kind"] == "log":
            state.events = (state.get("events", []) + [event["msg"]])[-80:]
    st.markdown(f":material/pending: **{state.get('stage','Starting analysis')}** · {job.elapsed}")
    with st.expander("Run details"):
        st.code("\n".join(state.get("events", [])), language=None, wrap_lines=True)
    if not job.single_step:
        st.button("Stopping…" if job.cancelling else "Stop run", icon=":material/stop:",
                  on_click=job.cancel, disabled=job.cancelling)


active = chats.active
running = active and not active[1].finished.is_set()
saved = list(chats.history())
current = next((c for c in saved if c["id"] == state.current), None)
signature = [(p.name, p.stat().st_mtime_ns) for p in (ROOT / "inbox").glob("*") if p.is_file()]
sources = datasets(signature)
with st.sidebar:
    st.html('<div class="wordmark"><span>✦</span> Perfect Store</div>')
    st.button("New chat", icon=":material/edit_square:", width="stretch", key="new", on_click=switch)
    if st.button("Report library", icon=":material/folder_open:", type="tertiary", key="library"):
        library()
    with st.expander("Data source", icon=":material/database:"):
        if current:
            st.write(current["source"] or "No dataset")
            st.caption(f"Sample of {current['sample']:,} rows" if current["sample"] else "All rows")
            st.caption("Start a new chat to change the source.")
        else:
            source = st.selectbox("Input file", sources, key="source")
            sample = st.number_input("Sample rows · 0 for all", min_value=0, step=500, key="sample")
        st.caption("Files come from the project’s inbox folder.")
    st.space("small")
    st.caption("Recent chats")
    if saved:
        search = st.text_input("Search chats", placeholder="Search chats", icon=":material/search:",
                               label_visibility="collapsed")
        with st.container(gap=None, key="history"):
            for item in saved:
                title = item["messages"][0]["text"]
                if search.casefold() in title.casefold():
                    busy = running and item["id"] == active[0]
                    st.button(title[:65], type="secondary" if item == current else "tertiary",
                              icon=":material/pending:" if busy else ":material/chat_bubble_outline:",
                              width="stretch", wrap=False, key="history_" + item["id"],
                              on_click=switch, args=(item["id"],))
    else:
        st.caption("Your conversations will appear here.")

if not current:
    current = dict(id=uuid4().hex, source=source, sample=sample or None, messages=[])
messages = current["messages"]
busy_here = running and active[0] == current["id"]
if running and not busy_here:
    st.button("View active run", icon=":material/pending:", on_click=switch, args=(active[0],))

prompt = None
if not messages:
    st.html('<div class="welcome"><div class="spark">✦</div><h1>What would you like to explore?</h1></div>')
    with st.container(key="composer", border=True, gap="small"):
        prompt = st.chat_input("Ask about your stores or run an analysis…", key="welcome_prompt")
        st.caption(f":material/database: {current['source'] or 'No source selected'} · "
                   + (f"{current['sample']:,} rows" if current["sample"] else "All rows"))
    with st.container(key="starters", gap="small"):
        for icon, title in [("radar", "Segment my stores and show radar charts"),
                            ("inventory_2", "Generate must-stock lists by segment"),
                            ("account_tree", "Run the full pipeline")]:
            if st.button(title, icon=f":material/{icon}:", type="tertiary", width="stretch"):
                prompt = title
else:
    st.caption(f":material/database: {current['source'] or 'No source'}  ·  "
               + (f"{current['sample']:,} rows" if current["sample"] else "All rows"))
    for i, message in enumerate(messages):
        if message["role"] == "user":
            with st.container(horizontal=True, horizontal_alignment="right"):
                with st.container(width="content", key=f"bubble_{i}"):
                    st.text(message["text"])
        else:
            with st.chat_message("assistant", avatar=":material/auto_awesome:"):
                st.markdown(message["text"])
                if message.get("run"):
                    results.render(message, f"{current['id']}_{i}")
    if busy_here:
        progress(active[1])
    elif messages[-1]["role"] == "user":
        st.warning("The previous request was interrupted. Send it again to retry.")
    elif messages[-1].get("task") == "segmentation" and not running:
        if st.button("Generate MSL for these segments", icon=":material/inventory_2:"):
            prompt = "Generate MSL for these segments"
    typed = st.chat_input("Ask a follow-up or run another analysis…", disabled=bool(busy_here))
    prompt = typed or prompt

if prompt:
    state.events = []
    state.stage = "Starting analysis"
    submit(prompt, current)
