"""报告结构：Prompt 要求的单遍结构化 Markdown 输出格式、AST 解析（兼向后兼容旧 JSON）与报告导出。"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

import json_repair
from markdown_it import MarkdownIt

from zhishe_contract import Segment, TaskType


@dataclass(frozen=True)
class SectionSpec:
    key: str
    title: str
    aliases: tuple[str, ...]
    kind: str  # text / tags / list / suggestions / color / segments


SECTIONS: dict[TaskType, list[SectionSpec]] = {
    TaskType.REFERENCE: [
        SectionSpec("summary", "总体结论", ("总体结论", "总体风格判断", "总体判断", "总结", "结论", "概述"), "text"),
        SectionSpec("style_tags", "风格标签", ("风格标签", "标签"), "tags"),
        SectionSpec("color", "调色推测", ("调色推测", "调色", "色彩", "颜色"), "color"),
        SectionSpec("structure", "剪辑结构分析", ("剪辑结构", "结构分析", "节奏", "剪辑"), "text"),
        SectionSpec("segments", "片段拆解", ("片段拆解", "分镜", "镜头拆解", "片段"), "segments"),
        SectionSpec("ai_hints", "疑似 AI 生成片段提示", ("AI 生成", "AI生成", "AI"), "list"),
        SectionSpec("reshoot", "仿拍方案", ("仿拍", "复刻", "拍摄方案", "拍摄建议"), "list"),
    ],
    TaskType.IMPROVE: [
        SectionSpec("summary", "总体判断", ("总体判断", "总体结论", "总结", "结论", "概述"), "text"),
        SectionSpec("style_tags", "风格标签", ("风格标签", "标签"), "tags"),
        SectionSpec("must_fix", "必须改", ("必须改", "必须修改", "必改"), "suggestions"),
        SectionSpec("should_fix", "建议改", ("建议改", "建议修改"), "suggestions"),
        SectionSpec("optional", "可选优化", ("可选优化", "可选", "锦上添花"), "suggestions"),
        SectionSpec("color", "调色建议", ("调色建议", "调色", "色彩"), "list"),
        SectionSpec("editing", "剪辑建议", ("剪辑建议", "剪辑", "节奏"), "list"),
        SectionSpec("style", "风格提升建议", ("风格提升", "风格"), "list"),
    ],
}

FIELD_LABELS = {
    "problem": "问题",
    "reason": "原因",
    "fix": "怎么改",
    "expected": "改完的效果",
    "range": "时间段",
    "shots": "镜头",
    "content": "画面内容",
    "purpose": "作用",
    "style": "风格判断",
    "reasons": "判断依据",
    "params": "参数建议",
    "lut": "LUT / 调色方向",
}

# 仅保留给旧 JSON 兼容测试与历史回填解析使用；新 Prompt 已改为单遍结构化 Markdown
JSON_EXAMPLES: dict[TaskType, dict[str, Any]] = {
    TaskType.REFERENCE: {
        "summary": "一句话结论",
        "style_tags": ["标签1", "标签2"],
        "color": {"style": "可能的风格", "reasons": ["判断依据"], "params": ["色温/对比/高光/阴影/饱和度等参数建议"], "lut": "可选 LUT 或调色方向"},
        "structure": "剪辑结构与节奏分析",
        "segments": [{"range": "0:00-0:04", "content": "画面内容", "purpose": "在整体中的作用"}],
        "ai_hints": ["疑似 AI 生成的片段与理由，没有就写空数组"],
        "reshoot": ["仿拍需要准备的镜头和拍法"],
    },
    TaskType.IMPROVE: {
        "summary": "一句话总体判断",
        "must_fix": [{"problem": "问题", "reason": "原因", "fix": "怎么改", "expected": "改完的效果"}],
        "should_fix": [{"problem": "问题", "reason": "原因", "fix": "怎么改", "expected": "改完的效果"}],
        "optional": [{"problem": "问题", "reason": "原因", "fix": "怎么改", "expected": "改完的效果"}],
        "color": ["调色建议"],
        "editing": ["剪辑建议"],
        "style": ["风格提升建议"],
        "tags": ["概括这支视频的标签"],
    },
}


def output_format(task_type: TaskType) -> str:
    """要求模型直接输出单遍结构化 Markdown（不再重复末尾 JSON），系统用 AST 解析成结构化报告。"""
    if task_type is TaskType.REFERENCE:
        return (
            "请直接用 Markdown 按下面标题依次作答（无需在末尾重复输出 JSON）：\n\n"
            "## 总体结论\n"
            "一段话概括核心风格、完成度与最值得学的地方。\n\n"
            "## 风格标签\n"
            "用顿号分隔 3–6 个标签，例如：城市夜景、青橙调色、快节奏剪辑\n\n"
            "## 调色推测\n"
            "- **风格判断**：可能的调色风格方向\n"
            "- **判断依据**：结合画面与客观指标说明理由\n"
            "- **参数建议**：色温 / 曝光 / 对比 / 高光 / 阴影 / 饱和度等可操作方向\n"
            "- **LUT / 调色方向**：可选参考方向（不确定就写不确定）\n\n"
            "## 剪辑结构分析\n"
            "结合镜头节奏、运镜与声音踩点分析整体结构。\n\n"
            "## 片段拆解\n"
            "| 时间段 | 镜头 | 画面内容 | 作用 |\n"
            "| --- | --- | --- | --- |\n"
            "| 0:00-0:04 | #01-#02 | 画面内容 | 在整体中的作用 |\n\n"
            "## 疑似 AI 生成片段提示\n"
            "- 仅在有明确迹象时列出（注明镜头号如 #03 与迹象）；没有则写“无明显迹象”。\n\n"
            "## 仿拍方案\n"
            "- 按器材/场景准备、机位运镜、拍摄顺序列出可执行要点。"
        )
    return (
        "请直接用 Markdown 按下面标题依次作答（无需在末尾重复输出 JSON）：\n\n"
        "## 总体判断\n"
        "一段话概括当前版本的核心优点与最紧迫短板。\n\n"
        "## 风格标签\n"
        "用顿号分隔 3–6 个标签，例如：城市夜景、手持跟拍、情绪短片\n\n"
        "## 必须改\n"
        "按优先级列出最影响观感的问题，每条注明具体镜头号（如 #03）：\n"
        "- **问题（镜头 #03）**：一句话说清问题\n"
        "  - 原因：为什么影响观感（结合画面与测量值）\n"
        "  - 怎么改：具体到镜头号、时长或调色参数的可执行改法\n"
        "  - 改完的效果：预期改善\n\n"
        "## 建议改\n"
        "格式同上。\n\n"
        "## 可选优化\n"
        "格式同上。\n\n"
        "## 调色建议\n"
        "- 结合客观指标给出可执行调色建议。\n\n"
        "## 剪辑建议\n"
        "- 结合镜头节奏、运镜与声音踩点给出可执行剪辑建议。\n\n"
        "## 风格提升建议\n"
        "- 给出整体风格进阶方向。"
    )


# ---------- 解析 ----------

_md = MarkdownIt("commonmark").enable("table")
_FENCE = re.compile(r"```(?:json|JSON)?\s*\n(.*?)```", re.DOTALL)
_NUMBERING = re.compile(r"^[\s#>*_`]*(?:第?[0-9一二三四五六七八九十]+[、.．)）:：章节部分]?)?\s*")
_INLINE_BOLD = re.compile(r"\*\*(.{1,24}?)\*\*\s*[：:]\s*(.+)")

# 镜头引用提取：#03 / #01-#03 / 镜头 3 / 镜头#03 / 第 3 个镜头 / 镜头 2-4
_SHOT_RANGE_RE = re.compile(r"(?:镜头\s*#?|#|第\s*)(\d{1,3})\s*(?:[-~–—到至]\s*#?(\d{1,3}))?(?:\s*个?镜头)?")
_TIME_RANGE_RE = re.compile(r"(\d{1,2}):(\d{2}(?:\.\d+)?)\s*(?:[-~–—到至]\s*(\d{1,2}):(\d{2}(?:\.\d+)?))?")


def extract_shot_refs(text: str) -> list[int]:
    """从文本里提取引用的镜头序号（1-based，去重保序，范围最多展开 6 个）。"""
    found: list[int] = []
    for match in _SHOT_RANGE_RE.finditer(text or ""):
        token = match.group(0)
        # 单独的 #123 如果紧跟中文标签且不是纯数字号段（例如 #城市夜景）不会匹配；过滤形如 00:03 中的数字（正则要求前缀）
        start = int(match.group(1))
        end = int(match.group(2)) if match.group(2) else start
        if start < 1 or start > 500:
            continue
        if end < start or end - start > 5:
            nums = [start]
        else:
            nums = list(range(start, end + 1))
        # 避免把纯 “第 1 版” 误认作镜头：如果前缀是“第”且不含“镜头”，跳过
        if token.startswith("第") and "镜头" not in token:
            continue
        for n in nums:
            if n not in found:
                found.append(n)
    return found[:6]


def _parse_clock(minutes: str, seconds: str) -> float:
    return int(minutes) * 60.0 + float(seconds)


def resolve_item_shots(item: Any, segments: list[Segment], limit: int = 3) -> list[Segment]:
    """把报告条目（dict 或文本）映射回分析包里的真实镜头对象，用于报告页挂载证据帧。"""
    if not segments:
        return []
    by_index = {seg.index: seg for seg in segments}
    indices: list[int] = []
    if isinstance(item, dict):
        raw_shots = item.get("shots")
        if isinstance(raw_shots, list):
            for val in raw_shots:
                if isinstance(val, int) and val in by_index and val not in indices:
                    indices.append(val)
        elif isinstance(raw_shots, str):
            for n in extract_shot_refs(raw_shots):
                if n in by_index and n not in indices:
                    indices.append(n)
        text_pool = " ".join(str(v) for k, v in item.items() if k != "shots" and isinstance(v, str))
    else:
        text_pool = str(item or "")

    if not indices:
        for n in extract_shot_refs(text_pool):
            if n in by_index and n not in indices:
                indices.append(n)

    # 若文本没有明确镜头号，尝试按时间段（如 0:04-0:08）匹配重叠镜头
    if not indices:
        range_str = item.get("range", "") if isinstance(item, dict) else text_pool
        m = _TIME_RANGE_RE.search(str(range_str or text_pool))
        if m:
            t_start = _parse_clock(m.group(1), m.group(2))
            t_end = _parse_clock(m.group(3), m.group(4)) if m.group(3) and m.group(4) else t_start + 0.1
            for seg in segments:
                if seg.end_sec >= t_start - 0.2 and seg.start_sec <= t_end + 0.2:
                    indices.append(seg.index)
    return [by_index[idx] for idx in indices[:limit] if idx in by_index]


def _normalize(heading: str) -> str:
    return re.sub(r"[\s*_`：:（）()【】\[\]]", "", _NUMBERING.sub("", heading))


def _match_section(heading: str, specs: list[SectionSpec]) -> SectionSpec | None:
    normalized = _normalize(heading).lower()
    for spec in specs:  # 先找完整标题，再找别名
        if _normalize(spec.title).lower() in normalized:
            return spec
    for spec in specs:
        if any(_normalize(alias).lower() in normalized for alias in spec.aliases):
            return spec
    return None


def _json_payload(text: str) -> dict[str, Any] | None:
    blocks = _FENCE.findall(text) or [text]
    for block in reversed(blocks):
        try:
            data = json_repair.loads(block)
        except Exception:  # noqa: BLE001
            continue
        if isinstance(data, dict) and data:
            return data
    return None


def _strip_json_block(text: str) -> str:
    matches = list(_FENCE.finditer(text))
    return (text[: matches[-1].start()] + text[matches[-1].end() :]).strip() if matches else text


def _exact_names(specs: list[SectionSpec]) -> set[str]:
    return {_normalize(name) for spec in specs for name in (spec.title, *spec.aliases)}


def _pseudo_heading(content: str, specs: list[SectionSpec]) -> tuple[SectionSpec, str] | None:
    content = content.strip()
    bold = re.fullmatch(r"\*\*(.{1,24}?)\*\*[：:]?", content)
    if bold:
        spec = _match_section(bold.group(1), specs)
        return (spec, "") if spec else None
    inline = _INLINE_BOLD.fullmatch(content)
    if inline and _normalize(inline.group(1)) in _exact_names(specs):
        return _match_section(inline.group(1), specs), inline.group(2).strip()
    bare = content.rstrip("：:")
    if len(bare) <= 16 and _normalize(bare) in _exact_names(specs):
        return _match_section(bare, specs), ""
    return None


def _heading_sections(text: str, specs: list[SectionSpec]) -> dict[str, str]:
    lines = text.splitlines()
    tokens = _md.parse(text)
    headings: list[tuple[int, int, SectionSpec | None, str]] = []
    for index, token in enumerate(tokens):
        if not token.map:
            continue
        if token.type == "heading_open":
            headings.append((token.map[0], token.map[1], _match_section(tokens[index + 1].content, specs), ""))
        elif token.type == "paragraph_open" and token.map[1] - token.map[0] == 1:
            found = _pseudo_heading(tokens[index + 1].content, specs)
            if found is not None:
                headings.append((token.map[0], token.map[1], *found))
    sections: dict[str, str] = {}
    for position, (start, end, spec, inline) in enumerate(headings):
        if spec is None:
            continue
        stop = headings[position + 1][0] if position + 1 < len(headings) else len(lines)
        body = "\n".join([inline, *lines[end:stop]]).strip()
        if body:
            sections[spec.key] = (sections.get(spec.key, "") + "\n\n" + body).strip()
    return sections


def _clean_md_inline(text: str) -> str:
    return re.sub(r"^\*\*|\*\*$", "", text.strip()).strip()


def _parse_suggestions(body: str) -> list[dict[str, Any]] | str:
    """把 Markdown 列表（含子项 原因/怎么改/改完的效果）解析成结构化条目。"""
    sub_field_map = {
        "问题": "problem",
        "原因": "reason",
        "怎么改": "fix",
        "修改建议": "fix",
        "改法": "fix",
        "改完的效果": "expected",
        "预期效果": "expected",
        "效果": "expected",
    }
    items: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None

    for raw_line in body.splitlines():
        if not raw_line.strip():
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" \t"))
        stripped = raw_line.strip()
        is_bullet = bool(re.match(r"^(?:[-*+]|\d+[.、)）])\s+", stripped))
        cleaned = re.sub(r"^(?:[-*+]|\d+[.、)）])\s+", "", stripped) if is_bullet else stripped

        # 识别带标签的行：**原因**：... 或 原因：...
        field_match = re.match(r"^\*{0,2}([^：:*]{1,18}?)\*{0,2}\s*[：:]\s*(.+)$", cleaned)
        matched_key = None
        if field_match:
            raw_label = field_match.group(1).strip()
            for cn, key in sub_field_map.items():
                if raw_label == cn or raw_label.startswith(cn + "（") or raw_label.startswith(cn + "("):
                    matched_key = key
                    break

        if is_bullet and indent == 0 and (matched_key is None or matched_key == "problem"):
            if current is not None:
                items.append(current)
            if field_match and matched_key == "problem":
                label_part = field_match.group(1).strip()
                val_part = field_match.group(2).strip()
                shots = extract_shot_refs(label_part + " " + val_part)
                # 保留问题里的镜头前缀上下文
                extra_tag = re.search(r"[（(]([^）)]+)[）)]", label_part)
                title = f"{extra_tag.group(1)}：{val_part}" if extra_tag and extra_tag.group(1) not in val_part else val_part
                current = {"problem": _clean_md_inline(title)}
                if shots:
                    current["shots"] = shots
            else:
                text_val = _clean_md_inline(cleaned)
                current = {"problem": text_val}
                shots = extract_shot_refs(text_val)
                if shots:
                    current["shots"] = shots
        elif current is not None and matched_key is not None and field_match is not None:
            val = field_match.group(2).strip()
            current[matched_key] = val
            shots = extract_shot_refs(val)
            if shots:
                existing = current.setdefault("shots", [])
                for n in shots:
                    if n not in existing:
                        existing.append(n)
        elif current is not None:
            # 补充到上一个字段或 problem
            target_key = next((k for k in ("expected", "fix", "reason") if k in current), "problem")
            current[target_key] = (current[target_key] + " " + cleaned).strip()

    if current is not None:
        items.append(current)
    return items if items else body


def _parse_segments_table(body: str) -> list[dict[str, Any]] | str:
    """把 Markdown 片段拆解表格解析成结构化列表，供报告页挂载对应帧缩略图。"""
    tokens = _md.parse(body)
    headers: list[str] = []
    rows: list[list[str]] = []
    in_head = False
    in_body = False
    current_row: list[str] = []
    for idx, tok in enumerate(tokens):
        if tok.type == "thead_open":
            in_head = True
        elif tok.type == "thead_close":
            in_head = False
        elif tok.type == "tbody_open":
            in_body = True
        elif tok.type == "tbody_close":
            in_body = False
        elif tok.type == "tr_open":
            current_row = []
        elif tok.type == "tr_close":
            if in_head and current_row:
                headers = current_row
            elif in_body and current_row:
                rows.append(current_row)
        elif tok.type == "inline" and (in_head or in_body):
            current_row.append(tok.content.strip())

    if not rows:
        return body

    col_map: dict[int, str] = {}
    for col_idx, name in enumerate(headers):
        norm = _normalize(name)
        if any(k in norm for k in ("时间", "时段", "区间")):
            col_map[col_idx] = "range"
        elif any(k in norm for k in ("镜头", "编号", "镜号")):
            col_map[col_idx] = "shots"
        elif any(k in norm for k in ("内容", "画面", "景别")):
            col_map[col_idx] = "content"
        elif any(k in norm for k in ("作用", "功能", "节奏", "意图")):
            col_map[col_idx] = "purpose"

    parsed: list[dict[str, Any]] = []
    for row in rows:
        entry: dict[str, Any] = {}
        for col_idx, cell in enumerate(row):
            key = col_map.get(col_idx)
            if key is None:
                fallback_keys = ["range", "content", "purpose"] if len(row) == 3 else ["range", "shots", "content", "purpose"]
                key = fallback_keys[col_idx] if col_idx < len(fallback_keys) else f"col_{col_idx}"
            if key == "shots":
                refs = extract_shot_refs(cell)
                if refs:
                    entry["shots"] = refs
                elif cell:
                    entry["shots_text"] = cell
            else:
                entry[key] = cell
        if "shots" not in entry:
            refs = extract_shot_refs(" ".join(str(v) for v in entry.values()))
            if refs:
                entry["shots"] = refs
        if any(entry.values()):
            parsed.append(entry)
    return parsed if parsed else body


def _parse_color_kv(body: str) -> dict[str, Any] | str:
    """把调色推测中的固定粗体键值列表解析成结构化字典。"""
    key_map = {
        "风格判断": "style",
        "风格": "style",
        "判断依据": "reasons",
        "依据": "reasons",
        "参数建议": "params",
        "参数": "params",
        "调色参数": "params",
        "lut": "lut",
        "调色方向": "lut",
    }
    data: dict[str, Any] = {}
    for raw_line in body.splitlines():
        stripped = re.sub(r"^[-*+]\s+", "", raw_line.strip())
        m = re.match(r"^\*{0,2}([^：:*]{1,20}?)\*{0,2}\s*[：:]\s*(.+)$", stripped)
        if not m:
            continue
        label = _normalize(m.group(1)).lower()
        val = m.group(2).strip()
        for prefix, key in key_map.items():
            if prefix in label:
                data[key] = val
                break
    return data if len(data) >= 2 else body


def _parse_bullet_list(body: str) -> list[str] | str:
    lines = [line for line in body.splitlines() if line.strip()]
    if not lines:
        return body
    if all(re.match(r"^(?:[-*+]|\d+[.、)）])\s+", line.strip()) for line in lines):
        return [re.sub(r"^(?:[-*+]|\d+[.、)）])\s+", "", line.strip()) for line in lines]
    return body


def _structure_markdown_sections(raw_sections: dict[str, str], specs: list[SectionSpec]) -> dict[str, Any]:
    spec_by_key = {spec.key: spec for spec in specs}
    result: dict[str, Any] = {}
    for key, body in raw_sections.items():
        spec = spec_by_key.get(key)
        if spec is None:
            continue
        if spec.kind == "tags":
            tags = _tags_from_text(body)
            result[key] = tags if tags else body
        elif spec.kind == "suggestions":
            result[key] = _parse_suggestions(body)
        elif spec.kind == "segments":
            result[key] = _parse_segments_table(body)
        elif spec.kind == "color":
            result[key] = _parse_color_kv(body)
        elif spec.kind == "list":
            result[key] = _parse_bullet_list(body)
        else:
            result[key] = body
    return result


def _tags_from_text(text: str) -> list[str]:
    items = re.findall(r"^\s*[-*+]\s*(.+)$", text, re.MULTILINE) or re.split(r"[,，、/|｜\n]+", text)
    tags = []
    for item in items:
        tag = re.sub(r"[#*`\[\]]", "", item).strip().strip("。.")
        if tag and len(tag) <= 16 and tag not in tags:
            tags.append(tag)
    return tags[:12]


def detect_type(text: str, data: dict[str, Any] | None) -> TaskType | None:
    scores = {}
    for task_type, specs in SECTIONS.items():
        keys = {spec.key for spec in specs} - {"summary", "color", "style_tags"}
        if data:
            scores[task_type] = len(keys & set(data))
        else:
            scores[task_type] = sum(any(alias in text for alias in spec.aliases) for spec in specs if spec.key in keys)
    best = max(scores, key=scores.get)
    others = [score for task_type, score in scores.items() if task_type != best]
    return best if scores[best] > max(others, default=0) else None


def parse_result(text: str, task_type: TaskType) -> dict[str, Any]:
    """返回 {"method", "sections", "tags", "detected_type", "markdown"}。"""
    specs = SECTIONS[task_type]
    keys = {spec.key for spec in specs}
    data = _json_payload(text)
    if data is not None and len((keys | {"tags"}) & set(data)) >= 2:
        sections: dict[str, Any] = {}
        for key in keys:
            val = data.get(key)
            if val not in (None, "", [], {}):
                sections[key] = val
        if "style_tags" not in sections and data.get("tags"):
            sections["style_tags"] = data["tags"]
        # 为 JSON 里的建议条目补充镜头引用提取
        for skey in ("must_fix", "should_fix", "optional"):
            if isinstance(sections.get(skey), list):
                for entry in sections[skey]:
                    if isinstance(entry, dict) and "shots" not in entry:
                        refs = extract_shot_refs(" ".join(str(v) for v in entry.values()))
                        if refs:
                            entry["shots"] = refs
        method = "json"
        markdown = _strip_json_block(text)
    else:
        markdown = text.strip()
        raw_sections = _heading_sections(markdown, specs)
        sections = _structure_markdown_sections(raw_sections, specs)
        method = "headings" if sections else "raw"
        data = None

    tags_source = sections.get("style_tags") if "style_tags" in sections else (data or {}).get("tags")
    if isinstance(tags_source, str):
        tags = _tags_from_text(tags_source)
    else:
        tags = [str(tag).strip() for tag in tags_source or [] if str(tag).strip()][:12]
    detected = detect_type(text, data if method == "json" else None)
    return {
        "method": method,
        "sections": sections,
        "tags": tags,
        "detected_type": detected.value if detected else None,
        "markdown": markdown,
    }


# ---------- 导出 ----------


def _value_markdown(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        lines = []
        for item in value:
            if isinstance(item, dict):
                parts = [
                    f"**{FIELD_LABELS.get(k, k)}**：{_inline(v)}"
                    for k, v in item.items()
                    if k != "shots" and v not in (None, "", [])
                ]
                lines.append("- " + "；".join(parts))
            else:
                lines.append(f"- {_inline(item)}")
        return "\n".join(lines)
    if isinstance(value, dict):
        return "\n".join(f"- **{FIELD_LABELS.get(k, k)}**：{_inline(v)}" for k, v in value.items() if v not in (None, "", []))
    return str(value)


def _inline(value: Any) -> str:
    if isinstance(value, list):
        return "、".join(_inline(item) for item in value)
    if isinstance(value, dict):
        return "；".join(f"{FIELD_LABELS.get(k, k)}：{_inline(v)}" for k, v in value.items())
    return str(value).strip()


def section_markdown(task_type: TaskType, structured: dict[str, Any]) -> list[tuple[SectionSpec, str]]:
    sections = structured.get("sections", {})
    return [(spec, _value_markdown(sections[spec.key])) for spec in SECTIONS[task_type] if spec.key in sections]


def export_markdown(title: str, task_type: TaskType, tags: list[str], structured: dict[str, Any], header_lines: list[str]) -> str:
    lines = [f"# {title}", "", f"类型：{task_type.label}"]
    if tags:
        lines.append("标签：" + "、".join(tags))
    lines += ["", *header_lines, ""]
    rendered = section_markdown(task_type, structured)
    if rendered:
        for spec, body in rendered:
            lines += [f"## {spec.title}", "", body, ""]
    else:
        lines += [structured.get("markdown", ""), ""]
    return "\n".join(lines).rstrip() + "\n"
