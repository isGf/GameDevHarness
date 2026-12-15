from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _parse_jsonl(trace_path: Path) -> list[dict[str, Any]]:
    if not trace_path.is_file():
        return []
    records: list[dict[str, Any]] = []
    try:
        with trace_path.open("r", encoding="utf-8", errors="replace") as stream:
            for line in stream:
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(item, dict) and isinstance(item.get("event"), str):
                    records.append(item)
    except OSError:
        return []
    return records


def _new_run(record: dict[str, Any]) -> dict[str, Any]:
    raw_input = record.get("user_input")
    if isinstance(raw_input, str) and raw_input.strip():
        title = " ".join(raw_input.split())[:80]
    elif record.get("resumed"):
        title = "恢复任务"
    else:
        title = "附件任务"
    skills = record.get("skills")
    return {
        "started_at": str(record.get("ts", "")),
        "title": title,
        "model": str(record.get("model", "")),
        "skills": [str(s) for s in skills] if isinstance(skills, list) else [],
        "status": "running",
        "error": "",
        "total_latency_ms": 0,
        "total_tokens": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "turns": [],
        "_turn_map": {},
        "_tool_map": {},
    }


def _ensure_turn(run: dict[str, Any], turn_no: int) -> dict[str, Any]:
    turn_map: dict[int, dict[str, Any]] = run["_turn_map"]
    if turn_no not in turn_map:
        entry = {
            "turn": turn_no,
            "latency_ms": 0,
            "usage": {},
            "tools": [],
        }
        turn_map[turn_no] = entry
        run["turns"].append(entry)
    return turn_map[turn_no]


def trace_review(trace_path: Path, run_id: int | None = None) -> dict[str, Any]:
    """Build a structured run-by-run summary from a session's JSONL trace file."""
    records = _parse_jsonl(trace_path)
    runs: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    last_turn = 0

    for record in records:
        event = record["event"]
        if event == "run_start":
            current = _new_run(record)
            runs.append(current)
            last_turn = 0
            continue

        if current is None:
            current = _new_run({"ts": record.get("ts", ""), "user_input": "历史记录"})
            runs.append(current)

        if event == "llm_response":
            turn_no = int(record.get("turn") or (last_turn + 1))
            last_turn = turn_no
            turn = _ensure_turn(current, turn_no)
            latency = int(record.get("latency_ms") or 0)
            turn["latency_ms"] = latency
            current["total_latency_ms"] += latency
            usage = record.get("usage")
            if isinstance(usage, dict):
                turn["usage"] = usage
                current["input_tokens"] += int(usage.get("input_tokens") or 0)
                current["output_tokens"] += int(usage.get("output_tokens") or 0)
                current["total_tokens"] += int(usage.get("total_tokens") or 0)

        elif event == "tool_call":
            turn_no = int(record.get("turn") if record.get("turn") is not None else last_turn)
            turn = _ensure_turn(current, turn_no)
            tc = record.get("tool_call") or {}
            tc_id = str(tc.get("id") or "")
            tc_name = str(tc.get("name") or "")
            if tc_name == "read_agent_skill":
                args = tc.get("arguments")
                skill_name = str(args.get("name") or "").strip() if isinstance(args, dict) else ""
                if skill_name and skill_name not in current["skills"]:
                    current["skills"].append(skill_name)
            tool_entry = {
                "id": tc_id,
                "name": tc_name,
                "approval": "",
                "risk_level": "",
                "source": "",
                "is_error": False,
                "latency_ms": 0,
                "output_preview": "",
            }
            turn["tools"].append(tool_entry)
            if tc_id:
                current["_tool_map"][tc_id] = tool_entry

        elif event == "tool_approval":
            tc_id = str(record.get("tool_call_id") or "")
            tool_entry = current["_tool_map"].get(tc_id)
            if tool_entry is not None:
                tool_entry["approval"] = str(record.get("decision") or "")
                tool_entry["risk_level"] = str(record.get("risk_level") or "")
                tool_entry["source"] = str(record.get("source") or "")

        elif event == "tool_result":
            tc_id = str(record.get("tool_call_id") or "")
            tool_entry = current["_tool_map"].get(tc_id)
            if tool_entry is None:
                turn_no = int(record.get("turn") if record.get("turn") is not None else last_turn)
                turn = _ensure_turn(current, turn_no)
                tool_entry = {
                    "id": tc_id,
                    "name": str(record.get("name") or ""),
                    "approval": "",
                    "risk_level": "",
                    "source": "",
                    "is_error": False,
                    "latency_ms": 0,
                    "output_preview": "",
                }
                turn["tools"].append(tool_entry)
            latency = int(record.get("latency_ms") or 0)
            tool_entry["is_error"] = bool(record.get("is_error"))
            tool_entry["latency_ms"] = latency
            tool_entry["output_preview"] = str(record.get("output_preview") or "")
            current["total_latency_ms"] += latency

        elif event == "run_complete":
            current["status"] = "completed"
            total_usage = record.get("total_usage")
            if isinstance(total_usage, dict) and total_usage.get("total_tokens"):
                current["total_tokens"] = int(total_usage.get("total_tokens") or current["total_tokens"])
                current["input_tokens"] = int(total_usage.get("input_tokens") or current["input_tokens"])
                current["output_tokens"] = int(total_usage.get("output_tokens") or current["output_tokens"])

        elif event == "error":
            current["status"] = "error"
            current["error"] = str(record.get("error") or "未知错误")

    if not runs:
        return {"runs": [], "trace_file": str(trace_path)}

    selected_idx = run_id if (run_id is not None and 0 <= run_id < len(runs)) else (len(runs) - 1)
    selected = runs[selected_idx]

    summaries = [
        {
            "id": idx,
            "title": r["title"],
            "status": r["status"],
            "turns": len(r["turns"]),
            "latency_ms": r["total_latency_ms"],
        }
        for idx, r in reversed(list(enumerate(runs)))
    ]

    detail = {
        "id": selected_idx,
        "started_at": selected["started_at"],
        "title": selected["title"],
        "model": selected["model"],
        "skills": selected["skills"],
        "status": selected["status"],
        "error": selected["error"],
        "total_latency_ms": selected["total_latency_ms"],
        "total_tokens": selected["total_tokens"],
        "input_tokens": selected["input_tokens"],
        "output_tokens": selected["output_tokens"],
        "turns": selected["turns"],
    }
    return {
        "runs": summaries,
        "run": selected_idx,
        "detail": detail,
        "trace_file": str(trace_path),
    }


def cache_analytics(trace_path: Path, *, max_calls: int = 48) -> dict[str, Any]:
    """Extract per-call prompt cache hit-rate series and summary from a session trace."""
    records = _parse_jsonl(trace_path)
    calls: list[dict[str, Any]] = []
    run_idx = -1
    run_title = "历史记录"
    run_model = ""

    for record in records:
        event = record["event"]
        if event == "run_start":
            run_idx += 1
            raw_input = record.get("user_input")
            if isinstance(raw_input, str) and raw_input.strip():
                run_title = " ".join(raw_input.split())[:60]
            elif record.get("resumed"):
                run_title = "恢复任务"
            else:
                run_title = "附件任务"
            run_model = str(record.get("model") or "")
            continue
        if event != "llm_response":
            continue
        if run_idx < 0:
            run_idx = 0
        usage = record.get("usage")
        if not isinstance(usage, dict):
            usage = {}
        input_tokens = int(usage.get("input_tokens") or 0)
        output_tokens = int(usage.get("output_tokens") or 0)
        raw_cached = usage.get("cached_input_tokens")
        if raw_cached is not None and input_tokens > 0:
            cached = max(0, min(int(raw_cached), input_tokens))
            uncached = input_tokens - cached
            hit_rate: float | None = round(cached / input_tokens, 4)
        else:
            cached = None
            uncached = None
            hit_rate = None

        raw_latency = record.get("latency_ms")
        latency_ms = int(raw_latency) if isinstance(raw_latency, (int, float)) and raw_latency >= 0 else None
        raw_ttft = record.get("ttft_ms")
        ttft_ms = int(raw_ttft) if isinstance(raw_ttft, (int, float)) and raw_ttft >= 0 else None
        raw_decode = record.get("decode_ms")
        decode_ms = int(raw_decode) if isinstance(raw_decode, (int, float)) and raw_decode >= 0 else None
        raw_tps = record.get("output_tps")
        output_tps: float | None = (
            round(float(raw_tps), 1)
            if isinstance(raw_tps, (int, float)) and raw_tps > 0
            else None
        )
        if output_tps is None and output_tokens > 0:
            gen_ms = decode_ms if (decode_ms is not None and decode_ms >= 50) else latency_ms
            if gen_ms is not None and gen_ms >= 50:
                output_tps = round(output_tokens / (gen_ms / 1000.0), 1)

        calls.append({
            "index": len(calls) + 1,
            "run": run_idx,
            "run_title": run_title,
            "turn": int(record.get("turn") or 0),
            "model": run_model,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cached_tokens": cached,
            "uncached_tokens": uncached,
            "hit_rate": hit_rate,
            "latency_ms": latency_ms,
            "ttft_ms": ttft_ms,
            "decode_ms": decode_ms,
            "output_tps": output_tps,
        })

    reported = [item for item in calls if item["hit_rate"] is not None]
    cached_total = sum(item["cached_tokens"] for item in reported)
    cache_input_total = sum(item["input_tokens"] for item in reported)
    uncached_total = max(0, cache_input_total - cached_total)
    cache_breaks = 0
    prev_rate: float | None = None
    for item in reported:
        rate = float(item["hit_rate"])
        if prev_rate is not None and (prev_rate - rate) >= 0.25:
            cache_breaks += 1
        prev_rate = rate

    ttft_values = [item["ttft_ms"] for item in calls if item["ttft_ms"] is not None]
    tps_values = [item["output_tps"] for item in calls if item["output_tps"] is not None]
    weighted_out = 0
    weighted_ms = 0
    for item in calls:
        if item["output_tokens"] > 0:
            gen_ms = item["decode_ms"] if (item["decode_ms"] is not None and item["decode_ms"] >= 50) else item["latency_ms"]
            if gen_ms is not None and gen_ms >= 50:
                weighted_out += item["output_tokens"]
                weighted_ms += gen_ms
    avg_tps = round(weighted_out / (weighted_ms / 1000.0), 1) if weighted_ms > 0 else (
        round(sum(tps_values) / len(tps_values), 1) if tps_values else None
    )

    summary = {
        "total_calls": len(calls),
        "reported_calls": len(reported),
        "cached_tokens": cached_total,
        "cache_input_tokens": cache_input_total,
        "uncached_tokens": uncached_total,
        "hit_rate": round(cached_total / cache_input_total, 4) if cache_input_total > 0 else None,
        "latest_hit_rate": reported[-1]["hit_rate"] if reported else None,
        "best_hit_rate": max((item["hit_rate"] for item in reported), default=None),
        "cache_breaks": cache_breaks,
        "latest_ttft_ms": ttft_values[-1] if ttft_values else None,
        "avg_ttft_ms": int(round(sum(ttft_values) / len(ttft_values))) if ttft_values else None,
        "latest_tps": tps_values[-1] if tps_values else None,
        "avg_tps": avg_tps,
    }
    return {
        "summary": summary,
        "calls": calls[-max_calls:] if max_calls > 0 else calls,
    }

