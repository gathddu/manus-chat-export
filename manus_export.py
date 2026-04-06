import sys
import re
import requests
from datetime import datetime, timezone, timedelta

API_BASE = "https://api.manus.im/api/chat"

def extract_session_id (input_str: str) -> str:
    
    match = re.search (r"share/([a-zA-Z0-9_-]+)", input_str)
    
    if match:
        return match.group(1)

    return input_str.strip().rstrip("/")

def fetch_json (url: str) -> dict:

    resp = requests.get(url, timeout = 30)
    resp.raise_for_status()

    return resp.json()

def ts_to_str (ts: int, utc_offset: int = -3) -> str:

    if not ts:
        return "N/A"

    dt = datetime.fromtimestamp(ts / 1000, tz = timezone(timedelta(hours=utc_offset)))

    return dt.strftime(f"%Y-%m-%d %H:%M:%S (UTC{utc_offset:+d})")

def collect_events(session_id: str) -> tuple[dict, list[dict]]:

    url_first = f"{API_BASE}/getSessionV2?sessionId={session_id}&type=shared&getFirstSegment=true"
    url_rest = f"{API_BASE}/getSessionV2?sessionId={session_id}&type=shared&getFirstSegment=false"
    
    print("Fetching first segment..")
    data_first = fetch_json(url_first)["data"]

    print("Fetching remaining segments..")
    data_rest = fetch_json(url_rest)["data"]

    seen_ids: set[str] = set()
    all_events: list[dict] = []

    for source in [data_first, data_rest]:
        for seg in source.get("segments", []):
            for event in seg.get("events", []):
                eid = event.get("id", "")
                if eid and eid not in seen_ids:
                    seen_ids.add(eid)
                    all_events.append(event)

    all_events.sort(key=lambda e: e.get("timestamp", 0))

    deduped: list[dict] = []
    seen_content: set[tuple] = set()

    for e in all_events:
        if e.get("type") == "chat":
            key = (e.get("timestamp"), e.get("sender"), (e.get("content", "") or "")[:100])
            if key in seen_content:
                continue
            seen_content.add(key)
        deduped.append(e)
    return data_first, deduped

def fetch_files(session_id: str) -> list[dict]:

    url = f"{API_BASE}/getSessionFilesV2?sessionId={session_id}&type=shared"
    print("Fetching files..")
    data = fetch_json(url)["data"]
    files = []
    for category in data.get("files", []):
        for item in category.get("raw", []):
            files.append({
                "type": item.get("type", "unknown"),
                "path": item.get("path", ""),
                "filename": item.get("filename", "")
            })
    return files

def build_markdown(session_id: str, session_meta: dict, events: list[dict], files: list[dict]) -> str:

    title = session_meta.get("title", "untitled")
    created_at = session_meta.get("createdAt", 0)
    updated_at = session_meta.get("updatedAt", 0)
    task_mode = session_meta.get("taskMode", "N/A")

    md: list[str] = []

    md.append(f"Manus: {title}")
    md.append("")
    md.append(f"Session ID: {session_id}")
    md.append(f"URL: https://manus.im/share/{session_id}")
    md.append(f"Created: {ts_to_str(created_at)}")
    md.append(f"Last updated: {ts_to_str(updated_at)}")
    md.append(f"Task Mode: {task_mode}")
    md.append("")
    md.append("---")
    md.append("")

    if files:
        md.append("Files in Conversation")
        md.append("")
        md.append("| # | Type | Filename | Path |")
        md.append("|---|------|----------|------|")
        for i, f in enumerate(files, 1):
            md.append(f"| {i} | {f['type']} | {f['filename']} | `{f['path']}` |")
        md.append("")
        md.append("---")
        md.append("")

    md.append("Conversation")
    md.append("")

    user_count = 0
    manus_count = 0

    for event in events:
        etype = event.get("type", "")
        timestamp = event.get("timestamp", 0)
        time_str = ts_to_str(timestamp)
        content = event.get("content", "") or ""
        contents = event.get("contents", []) or []
        attachments = event.get("attachments", []) or []
        sender = event.get("sender", "")

        if etype == "chat":
            if not content and not contents and not attachments:
                continue

            if sender == "user":
                label = "USER"
                user_count += 1
            elif sender == "assistant":
                label = "MANUS"
                manus_count += 1
            else:
                label = sender.upper() if sender else "SYSTEM"

            md.append(f"[{label}] {time_str}")
            md.append("")

            if content:
                md.append(content)
                md.append("")

            for c in contents:
                c_type = c.get("type", "")
                c_text = c.get("text", "")
                c_url = c.get("url", "") or c.get("imageUrl", "") or c.get("fileUrl", "")
                c_name = c.get("filename", "") or c.get("fileName", "")
                if c_type == "text" and c_text and not content:
                    md.append(c_text)
                    md.append("")
                elif c_type in ("image_url", "image"):
                    md.append(f"[Image] {c_url or c_name or 'attached file'}")
                    md.append("")
                elif c_type == "file":
                    md.append(f"[File] {c_name or c_url or 'attached file'}")
                    md.append("")

            for att in attachments:
                att_name = att.get("filename", "") or att.get("fileName", "") or att.get("name", "")
                att_url = att.get("url", "") or att.get("fileUrl", "")
                att_path = att.get("path", "")
                att_type = att.get("type", "")
                if att_name or att_url or att_path:
                    md.append(f"[Attachment: {att_type}] {att_name or att_path or att_url}")
                    md.append("")

        elif etype == "planUpdate":
            tasks = event.get("tasks", [])
            if tasks:
                md.append(f"[PLAN UPDATE] {time_str}")
                md.append("")
                for t in tasks:
                    status = t.get("status", "")
                    icon = {"done": "✅", "doing": "🔁", "todo": "⌛"}.get(status, "⌛")
                    md.append(f"> {icon} {t.get('title', '')}")
                md.append("")

        elif etype == "newPlanStep":
            step_title = event.get("title", "")
            if step_title:
                md.append(f"[NEW PLAN STEP] {time_str}")
                md.append("")
                md.append(f"> {step_title}")
                md.append("")

        elif etype == "explanation":
            if content:
                md.append(f"[MANUS THINKING] {time_str}")
                md.append("")
                md.append(f"> {content}")
                md.append("")

        elif etype == "statusUpdate":
            brief = event.get("brief", "")
            desc = event.get("description", "")
            if brief or desc:
                md.append(f"[STATUS] {time_str}")
                md.append("")

        elif etype == "toolUsed":
            tool = event.get("tool", "")
            if tool:
                md.append(f"[TOOL: {tool}] {time_str}")
                md.append("")
                tool_brief = event.get("brief", "")
                tool_desc = event.get("description", "")
                status = event.get("status", "")
                if tool_brief:
                    md.append(f"> {tool_brief}")
                if tool_desc and tool_desc != tool_brief:
                    md.append(f"> {tool_desc}")
                if status:
                    md.append(f"> Status: {status}")
                md.append("")

        elif etype == "deploySuccess":
            md.append(f"[DEPLOY SUCCESS] {time_str}")
            md.append("")
            deploy_type = event.get("deployType", "")
            if deploy_type:
                md.append(f"> Deploy type: {deploy_type}")
                md.append("")

        elif etype == "contextTooLong":
            md.append (f"> [CONTEXT TOO LONG] {time_str}")
            md.append("")
            md.append("> The conversation context was automatically compacted by the system.")
            md.append("")

        elif etype == "autoSnipStart":
            md.append(f"[AUTO COPACTION START] {time_str}")
            md.append("")
            if content:
                md.append(f"> {content}")
                md.append("")

        elif etype == "autoSnipEnd":
            md.append(f"[AUTO COMPACTION END] {time_str}")
            md.append("")
            if content:
                md.append(f"> {content}")
                md.append("")

        elif etype == "knowledgeSuggested":
            resources = event.get("resources", [])
            if resources:
                md.append(f"[KNOWLEDGE SUGGESTED] {time_str}")
                md.append("")
                for r in resources:
                    r_title = r.get("title", "")
                    r_content = r.get("content", "")
                    r_use = r.get("useWhen", "")
                    if r_title:
                        md.append(f"> {r_title}")

                    if r_content:
                        md.append(f"> {r_content[:500]}")
                    if r_use:
                        md.append(f"> Use when: {r_use}")
                md.append("")

        elif etype == "followUpEnded":
            md.append(f"[FOLLOW UP ENDED] {time_str}")
            md.append("")

        elif etype == "taskModeChanged":
            md.append (f"[TASK MODE CHANGED] {time_str}")
            md.append("")

        elif etype == "sessionProjectChanged":
            md.append(f"[SESSION PROJECT CHANGED {time_str}]")
            md.append("")

        elif etype == "fileOperationPromotion":
            md.append(f"[FILE OPERATION] {time_str}")
            md.append("")

    md.append("---")
    md.append("")
    md.append("SUMMARY STATISTICS")
    md.append("")
    md.append(f"- User messages: {user_count}")
    md.append(f"- Manus messages: {manus_count}")
    md.append(f"- Total events (all types): {len(events)}")
    md.append(f"- Total files referenced: {len(files)}")
    md.append(f"- Conversation span: {ts_to_str(created_at)} to {ts_to_str(updated_at)}")
    md.append("")

    return "\n".join(md)
        
def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    session_id = extract_session_id(sys.argv[1])
    output_file = sys.argv[2] if len(sys.argv) > 2 else f"manus_{session_id}.md"

    print(f"Session ID: {session_id}")
    print(f"Output file: {output_file}")
    print()

    session_meta, events = collect_events(session_id)
    files = fetch_files(session_id)

    markdown = build_markdown(session_id, session_meta, events, files)
    
    with open(output_file, "w", encoding="utf-8") as f:
        f.write(markdown)

    user_msgs = sum(1 for e in events if e.get("type") == "chat" and e.get("sender") == "user")
    manus_msgs = sum(1 for e in events if e.get("type") == "chat" and e.get("sender") == "assistant")

    print(f"Done.")
    print(f"   User messages: {user_msgs}")
    print(f"   Manus messages: {manus_msgs}")
    print(f"   Total events: {len(events)}")
    print(f"   Files: {len(files)}")
    print(f"   Output: {output_file}")

if __name__ == "__main__":
    main()

