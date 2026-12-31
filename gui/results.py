"""Render a chat turn from the files produced by its run."""
from base64 import b64encode
from html import escape

import pandas as pd
import streamlit as st

from workbench.server import artifacts


@st.cache_data(max_entries=24)
def summary(folder, modified):
    return artifacts.run_summary(folder)


@st.cache_data(max_entries=16)
def selections(path, modified):
    from agents.space_allocation_agent import load_msl_bucket

    groups = {}
    with pd.ExcelFile(path) as book:
        for name in book.sheet_names:
            if not name.lower().startswith(("seg", "bucket")):
                continue
            rows = load_msl_bucket(book, name)
            if rows.empty:
                continue
            chosen = rows[rows["SELECTED"]].sort_values("RANKING")
            groups[name] = chosen[["PRODUCT DESCRIPTION", "BRAND", "PPG", "SKU_TYPE"]].rename(
                columns={"PRODUCT DESCRIPTION": "SKU", "BRAND": "Brand", "SKU_TYPE": "Type"})
    return groups


@st.cache_data(max_entries=12)
def slides(path, modified):
    """Responsive preview of the text, tables, pictures and blocks in our decks."""
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    deck = Presentation(str(path))
    width, height = deck.slide_width, deck.slide_height
    pages = []
    for slide in deck.slides:
        parts = [f'<div style="container-type:inline-size;background:white;color:#142b45;'
                 f'position:relative;overflow:hidden;aspect-ratio:{width}/{height};border:1px solid #dae1ec">']
        for shape in slide.shapes:
            box = (f"position:absolute;left:{100*shape.left/width}%;top:{100*shape.top/height}%;"
                   f"width:{100*shape.width/width}%;height:{100*shape.height/height}%;overflow:hidden;")
            if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                image = shape.image
                data = b64encode(image.blob).decode()
                parts.append(f'<img alt="Slide chart" style="{box}" src="data:{image.content_type};base64,{data}">')
            elif shape.has_table:
                parts.append(f'<div style="{box}"><table style="font:1.08cqw Arial;width:100%;height:100%">')
                for i, row in enumerate(shape.table.rows):
                    color = "background:#193451;color:white" if i == 0 else "background:#f1f5fb"
                    cells = "".join(f'<td style="padding:.16cqw">{escape(c.text)}</td>' for c in row.cells)
                    parts.append(f'<tr style="{color}">{cells}</tr>')
                parts.append("</table></div>")
            elif shape.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE:
                if shape.fill.type == 1 and shape.fill.fore_color.type == 1:
                    parts.append(f'<div style="{box}background:#{shape.fill.fore_color.rgb}"></div>')
            elif shape.has_text_frame:
                parts.append(f'<div style="{box}font:1cqw/1.12 Calibri,Arial;padding:.25cqw .55cqw">')
                for para in shape.text_frame.paragraphs:
                    align = {2: "center", 3: "right"}.get(para.alignment, "left")
                    parts.append(f'<div style="text-align:{align}">')
                    for run in para.runs:
                        font = run.font
                        size = 95 * (font.size or 152400) / width
                        color = str(font.color.rgb) if font.color.type == 1 else "142b45"
                        parts.append(f'<span style="font-size:{size}cqw;color:#{color};'
                                     f'font-weight:{700 if font.bold else 400}">{escape(run.text)}</span>')
                    parts.append("</div>")
                parts.append("</div>")
        pages.append("".join(parts) + "</div>")
    return pages


def download(path, title, key):
    st.download_button(title, path.read_bytes(), file_name=path.name, mime=artifacts.mime_for(path.name),
                       key=key, icon=":material/download:", on_click="ignore")


def render(message, key):
    folder = artifacts.OUTPUTS_DIR / message["run"]
    if not folder.is_dir():
        st.warning("The saved output folder is no longer available.")
        return
    files = {k: folder / v for k, v in message["files"].items() if (folder / v).is_file()}
    if len(files) < len(message["files"]):
        st.warning("Some files from this run are no longer available.")
    task = message["task"]
    if task != "msl":
        combined = next(folder.glob("all_segments*.csv"), None)
        if combined:
            data = summary(folder, combined.stat().st_mtime_ns)
            segments = data.get("segments", [])
            if not data:
                st.warning("The combined outlet CSV could not be read. Other reports are available below.")
            if segments:
                st.markdown(f"**{data['outlets']:,} outlets** across **{len(segments)} segments**. "
                            f"The largest is {segments[0]['label']} ({segments[0]['pct_universe']}%).")
                st.dataframe([{"Segment": s["label"], "Outlets": s["outlets"],
                               "Share": f"{s['pct_universe']}%", "Avg VPO": s["avg_vpo"]}
                              for s in segments], hide_index=True, alt="Outlet counts and sales by segment")
        charts = sorted((folder / "charts").glob("radar_cluster_*.png"))
        if charts:
            with st.container(horizontal=True):
                for chart in charts:
                    st.image(str(chart), width=310, alt=f"Segment {chart.stem.split('_')[-1]} profile versus average")
        if "pptx" in files:
            with st.expander("Preview slides", icon=":material/slideshow:", on_change="rerun") as viewer:
                if viewer.open:
                    try:
                        pages = slides(files["pptx"], files["pptx"].stat().st_mtime_ns)
                        index = st.selectbox("Slide", range(len(pages)), key=f"{key}_slide",
                                             format_func=lambda n: f"Slide {n+1} of {len(pages)}")
                        st.html(pages[index])
                    except Exception:
                        st.warning("Preview unavailable. Download the PowerPoint to see the slides.")
        with st.container(horizontal=True):
            for kind, label in [("pptx", "PowerPoint"), ("excel", "Segments"), ("priority_excel", "Priority")]:
                if kind in files:
                    download(files[kind], label, key + kind)
            if combined:
                download(combined, "Outlet CSV", key + "csv")
    if task != "segmentation" and "msl" in files:
        path = files["msl"]
        try:
            groups = selections(path, path.stat().st_mtime_ns)
        except Exception:
            groups = {}
            st.warning("This workbook could not be previewed. Check the downloaded file.")
        if groups:
            name = st.selectbox("Must-stock list by segment", list(groups), key=key + "group")
            rows = groups[name]
            st.caption(f"{len(rows)} selected SKUs")
            st.dataframe(rows, hide_index=True, alt=f"Selected products for {name}")
        download(path, "MSL workbook", key + "msl")
    if "space_allocation" in files:
        download(files["space_allocation"], "Space allocation", key + "space")
