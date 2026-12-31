"""Local conversations, prompt routing and single-run coordination."""
import json
import re
from pathlib import Path
from threading import Lock
from uuid import uuid4

from gui.runner import PipelineRunner
from workbench.server import artifacts, copilot

ROOT = artifacts.PROJECT_ROOT
HISTORY = ROOT / "logs" / "chats"
_lock = Lock()
active = None


def history():
    for path in sorted(HISTORY.glob("*.json"), key=lambda p: p.stat().st_mtime_ns, reverse=True):
        yield json.loads(path.read_text(encoding="utf-8"))


def save(chat):
    HISTORY.mkdir(parents=True, exist_ok=True)
    path = HISTORY / f"{chat['id']}.json"
    temp = path.with_suffix(f".{uuid4().hex}.tmp")
    temp.write_text(json.dumps(chat, ensure_ascii=False), encoding="utf-8")
    temp.replace(path)


def intent(prompt):
    text = prompt.lower().strip()
    if re.search(r"\b(don't|do not|without running|explain|why|compare|summari[sz]e|describe)\b", text):
        return "ask"
    if re.match(r"^(what|which|when|how|where|who|tell me)\b", text):
        return "ask"
    if re.search(r"\b(full|entire|complete|end.to.end|all)\s+(pipeline|analysis|workflow|steps)\b|space allocation|planogram|run (the )?pipeline", text):
        return "full"
    if re.search(r"\b(msls?|must[ -]?stock|sku list|assortment|mslskus?|show (the )?skus)\b", text):
        if re.search(r"\b(segmentation|cluster(?:ing)?|radar|pptx?|powerpoint|deck)\b", text):
            return "combined"
        return "msl"
    if re.search(r"\b(segment\w*|cluster\w*|radars?|pptx?|powerpoint|deck|prioriti[sz]\w*)\b", text):
        if re.search(r"\b(run|rerun|execute|rebuild|regenerate|segment my|segment the)\b", text):
            return "segmentation"
        if re.search(r"\b(show|open|display|view|download|see|share)\b", text):
            return "view"
        if re.search(r"\b(which|how|what|where|who|tell|describe)\b", text):
            return "ask"
        return "segmentation"
    return "ask"


def generate_msl(csv):
    import pandas as pd
    from pipeline import load_config, run_msl_from_df

    config = load_config(str(ROOT))
    _, key, model = copilot._resolve_model()
    data = pd.read_csv(csv, dtype={"OUTLET_UID_EDITED": str}, low_memory=False)
    labels = {
        int(row.cluster): {
            "label": row.segment_label,
            "description": getattr(row, "segment_description", ""),
            "confidence": getattr(row, "segment_confidence", ""),
            "validation": {"weak_or_non_actionable": getattr(row, "segment_review_flag", False)},
        }
        for row in data.drop_duplicates("cluster").itertuples()
    }
    sku = ROOT / config.get("inbox_dir", "inbox") / config["sku_file"]
    path = run_msl_from_df(data, str(sku), str(csv.parent), api_key=key, model=model, labels=labels)
    return {"output_dir": str(csv.parent), "msl": path}


def result_message(task, result):
    folder = Path(result["output_dir"])
    files = {k: Path(v).name for k, v in result.items()
             if k in ("msl", "excel", "priority_excel", "pptx", "space_allocation") and v}
    if task == "msl":
        title = "Here are the must-stock SKUs for each segment."
    else:
        title = "Here are your store segments."
    if task != "segmentation" and not files.get("msl"):
        title = "I couldn't create the MSL. Check that the SKU file contains matching outlet IDs."
    if task == "full" and not files.get("space_allocation"):
        title += " Space allocation was skipped."
    return dict(role="ai", text=title, run=folder.name, task=task, files=files)


def start(chat, task, prior_csv=None):
    """One pipeline per local GUI process, even across browser tabs."""
    global active
    with _lock:
        if active and not active[1].finished.is_set():
            return False
        runner = PipelineRunner()

        def finish(job):
            if job.aborted:
                reply = dict(role="ai", text="Run stopped.")
            elif job.error:
                reply = dict(role="ai", text="Run failed. " + job.error.strip().splitlines()[-1])
            else:
                reply = result_message(task, job.result)
            chat["messages"].append(reply)
            save(chat)

        save(chat)
        active = (chat["id"], runner)
        try:
            runner.start(str(ROOT / "inbox" / chat["source"]), str(ROOT), chat["sample"],
                         task="msl" if task == "combined" else task,
                         prior_csv=prior_csv, on_finish=finish)
        except Exception:
            active = None
            raise
        return True
