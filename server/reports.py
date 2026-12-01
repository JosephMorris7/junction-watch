"""PDF and CSV exports built only from the stored analysis result."""
import csv
import io
import time
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

NOTICE = ("Prototype analysis of recorded footage. Recommendations are simulated and were not applied to any "
          "traffic signal. Items marked 'estimated' are indicators that need human review.")


def show(value, unit=""):
    return "Not measured" if value is None else f"{value}{unit}"


def clock(seconds):
    return f"{int(seconds // 60):02d}:{seconds % 60:04.1f}"


def names(result):
    return {a["id"]: a.get("name") or f"Approach {a['id']}" for a in result["approaches"] if a["configured"]}


def tables(result):
    """Name -> (header, rows). Shared by the CSV files and the PDF."""
    label = names(result)
    approaches = [["Approach", "Direction", "Vehicles", "Average queue", "Peak queue", "Peak queue (m)",
                   "Average wait (s)", "Longest wait (s)", "Occupancy", "Stop-line crossings", "Turns", "Condition"]]
    for a in result["approaches"]:
        if not a["configured"]:
            approaches.append([a["id"], "Not configured"] + [""] * 10)
            continue
        turns = ", ".join(f"{k}: {v}" for k, v in a["turns"].items()) if a["turns"] is not None else "Not measured"
        approaches.append([label[a["id"]], a["direction"] or "Unassigned", a["vehicle_count"], a["average_queue"],
                           a["peak_queue"], show(a["peak_queue_m"]), show(a["average_wait_s"]),
                           show(a["longest_wait_s"]), f"{a['density']:.0%}", show(a["throughput"]),
                           turns or "None seen", a["condition"]])
    events = [["ID", "Time", "Level", "Category", "Approach", "Objects", "Basis", "Explanation"]]
    for e in result["events"]:
        objects = ", ".join(f"{o['type'].replace('_', ' ')} {o['id'] % 10_000_000}" for o in e["objects"])
        events.append([e["id"], clock(e["t"]), e["level"], e["category"], label.get(e["approach"], e["approach"]), objects, e["basis"],
                       e["explanation"]])
    keys = list(result["timeline"][0]) if result["timeline"] else []
    timeline = [keys] + [[row.get(k, "") for k in keys] for row in result["timeline"]]
    plan = [["Step", "Start", "End", "Type", "Approaches", "Green (s)", "Walk (s)", "Action", "Reasons"]]
    for s in result["plan"]:
        plan.append([s["index"] + 1, clock(s["start_s"]), clock(s["end_s"]), s["type"],
                     ", ".join(label[a] for a in s["approaches"]),
                     s["green_s"] or "", s["walk_s"] or "", s["action"], "; ".join(s["reasons"])])
    return {"approaches": approaches, "events": events, "timeline": timeline, "plan": plan}


def to_csv(rows):
    out = io.StringIO()
    writer = csv.writer(out)
    for row in rows:
        # Stop spreadsheet programs from running text as a formula.
        writer.writerow(["'" + v if isinstance(v, str) and v[:1] in "=+-@\t\r" else v for v in row])
    return "﻿" + out.getvalue()


def to_pdf(result, video_name, decisions, heatmap):
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), leftMargin=32, rightMargin=32, topMargin=30,
                            bottomMargin=30, title="Junction analysis report")
    styles = getSampleStyleSheet()
    small = styles["BodyText"].clone("small", fontSize=7.5, leading=9)
    story = []
    paragraph = lambda value, style=styles["BodyText"]: Paragraph(escape(str(value)), style)

    def heading(value):
        story.extend([Spacer(1, 8), paragraph(value, styles["Heading2"])])

    def table(rows, widths=None):
        data = [[paragraph(v, small) for v in row] for row in rows]
        item = Table(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
        item.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#bbbbbb")),
                                  ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8eef7")),
                                  ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        story.append(item)

    o, p, data = result["overview"], result["pedestrians"], tables(result)
    story.append(paragraph("Junction traffic and pedestrian safety report", styles["Title"]))
    story.append(paragraph(f"Video: {video_name}  |  Generated: {time.strftime('%d %b %Y %H:%M')}"))
    story.append(paragraph(NOTICE, styles["Italic"]))
    heading("Overall statistics")
    table([["Analysed", "Vehicles", "Pedestrians", "Congestion (last 10 s)", "Average vehicle wait",
            "Safety alerts", "High or critical"],
           [clock(o["duration_s"]), o["vehicles"], o["pedestrians"], o["congestion"],
            show(o["average_vehicle_wait_s"], " s"), o["alerts"], o["high_risk"]]])
    heading("Approach analysis: counts, queues and waiting")
    table(data["approaches"], [70, 55, 46, 48, 40, 48, 50, 50, 52, 56, 130, 56])
    heading("Pedestrian activity and safety")
    table([["Measure", "Value"]] + [[label, show(p[key])] for label, key in (
        ("Pedestrians tracked", "total"), ("Peak waiting", "peak_waiting"),
        ("Average wait (s)", "average_wait_s"), ("Longest wait (s)", "longest_wait_s"),
        ("Used a crossing", "used_crossing"), ("Average crossing time (s)", "average_crossing_s"),
        ("Walking outside crossings", "outside_crossing"), ("Blocked crossing events", "blocked_crossings"),
        ("Near-miss indicators (TTC or PET)", "conflicts"))], [220, 120])
    heading("Congestion over time (peak queue per 10 s)")
    keys = [k for k in data["timeline"][0] if k.startswith("queue_")]
    rows = result["timeline"]
    step = max(1, len(rows) // 60)
    label = names(result)
    table([["From"] + [f"Queue: {label[k[-1]]}" for k in keys] + ["Vehicles", "Pedestrians", "Events"]]
          + [[clock(r["start_s"])] + [r[k] for k in keys] + [r["vehicles"], r["pedestrians"], r["events"]]
             for r in rows[::step]])
    if step > 1:
        story.append(paragraph(f"Every {step}th interval shown. The timeline CSV has all of them.", small))
    heading("Safety incidents and near-miss indicators")
    if result["events"]:
        table(data["events"][:151], [26, 40, 44, 130, 48, 100, 50, 330])
        if len(result["events"]) > 150:
            story.append(paragraph("First 150 events shown. The events CSV has all of them.", small))
    else:
        story.append(paragraph("None flagged. This does not prove the junction is safe."))
    heading("Simulated traffic-management plan")
    if result["plan"]:
        table(data["plan"][:61], [30, 40, 40, 60, 60, 45, 40, 180, 270])
        if len(result["plan"]) > 60:
            story.append(paragraph("First 60 steps shown. The plan CSV has all of them.", small))
        story.append(paragraph("Constraints: " + "; ".join(result["plan"][-1]["constraints"]), small))
    if decisions:
        heading("Officer review of recommendations")
        table([["Step", "Decision", "By"]] + [[d["step"] + 1, d["decision"], d["username"]] for d in decisions])
    heading("Key observations and suggested interventions")
    table([["Observation", "Suggested intervention"]]
          + [[x["finding"], x["intervention"]] for x in result["observations"]], [380, 380])
    heading("Limits of this analysis")
    for note in result["dependencies"]:
        story.append(paragraph("• " + note))
    if not result["meta"]["auto_rickshaw_supported"]:
        story.append(paragraph("• The detection model has no auto-rickshaw class."))
    if heatmap.exists():
        width, height = result["meta"]["frame_size"]
        scale = min(500 / width, 330 / height)
        heading("Pedestrian presence heatmap (presence, not risk)")
        story.append(Image(str(heatmap), width=width * scale, height=height * scale, hAlign="LEFT"))
    doc.build(story)
    return buffer.getvalue()
