"""Validate one AMC audience-exposure CSV and build an offline dashboard.

Uses only the Python standard library. Run `inspect` before `build` in the
Skill workflow; `build` validates the same input again before writing.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import sys
from collections import defaultdict
from html import escape
from pathlib import Path


SP_ONLY = "Exposed - Sp. Ads"
DSP_ONLY = "Exposed - DSP"
BOTH = "Exposed - DSP & Sp. Ads"
UNEXPOSED = "Not Exposed"
CATEGORIES = (SP_ONLY, DSP_ONLY, BOTH, UNEXPOSED)
REQUIRED = ("exposure", "segment_id", "segment_name", "user_count")
TEMPLATE = Path(__file__).resolve().parent.parent / "assets" / "dashboard_template.html"
TEMPLATE_SHA256 = "2379b095bfd19ca3abe68ec9f3b207d49fcbc40c2de135d43991884f33ac0e7e"


class InputError(ValueError):
    pass


def read_csv(path: Path) -> dict:
    if path.suffix.lower() != ".csv":
        raise InputError("需要上传 CSV 表格；当前文件不是 .csv。")
    if not path.is_file():
        raise InputError(f"找不到上传的 CSV：{path}")
    raw = path.read_bytes()
    if not raw:
        raise InputError("CSV 文件为空。")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise InputError("CSV 必须为 UTF-8 编码（允许 BOM）。") from exc

    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        header = next(reader)
    except StopIteration as exc:
        raise InputError("CSV 缺少表头。") from exc
    except csv.Error as exc:
        raise InputError(f"CSV 表头格式错误：{exc}") from exc
    header = [cell.strip() for cell in header]
    if len(header) != len(set(header)):
        raise InputError("CSV 表头存在重复字段。")
    missing = [field for field in REQUIRED if field not in header]
    if missing:
        raise InputError("CSV 缺少必需字段：" + ", ".join(missing))
    index = {name: header.index(name) for name in REQUIRED}

    records: list[dict] = []
    by_id: dict[str, list[dict]] = defaultdict(list)
    id_reasons: dict[str, set[str]] = defaultdict(set)
    try:
        for record_number, cells in enumerate(reader, 2):
            row = {field: (cells[position].strip() if position < len(cells) else "")
                   for field, position in index.items()}
            segment_id, name = row["segment_id"], row["segment_name"]
            reasons: set[str] = set()
            if len(cells) != len(header):
                reasons.add("列数与表头不一致")
            if row["exposure"] not in CATEGORIES:
                reasons.add("曝光类别不受支持")
            if not re.fullmatch(r"[0-9]+", row["user_count"]):
                reasons.add("人数不是非负整数")
            if not segment_id and not name:
                reasons.add("缺少人群ID和名称")
            elif not segment_id:
                reasons.add("缺少人群ID")
            elif not name:
                reasons.add("缺少人群名称")
            record = {"record_number": record_number, "source_line": reader.line_num,
                      "cells": cells, "row": row, "reasons": reasons}
            records.append(record)
            if segment_id:
                by_id[segment_id].append(record)
                id_reasons[segment_id].update(reasons)
    except csv.Error as exc:
        raise InputError(f"CSV 引号或分隔符格式错误：{exc}") from exc

    if not records:
        raise InputError("CSV 没有人群记录。")
    for segment_id, group in by_id.items():
        names = {record["row"]["segment_name"] for record in group if record["row"]["segment_name"]}
        if len(names) > 1:
            id_reasons[segment_id].add("同一ID人群名称冲突")
        categories = [record["row"]["exposure"] for record in group
                      if record["row"]["exposure"] in CATEGORIES]
        if len(categories) != len(set(categories)):
            id_reasons[segment_id].add("同一ID曝光类别重复")

    present = {record["row"]["exposure"] for segment_id, group in by_id.items()
               if not id_reasons[segment_id] for record in group}
    has_dsp = DSP_ONLY in present or BOTH in present
    needed = CATEGORIES if has_dsp else (SP_ONLY, UNEXPOSED)
    ranked: list[dict] = []
    for segment_id, group in by_id.items():
        if id_reasons[segment_id]:
            continue
        counts = {record["row"]["exposure"]: int(record["row"]["user_count"])
                  for record in group}
        missing = [category for category in needed if category not in counts]
        if missing:
            id_reasons[segment_id].add("缺少必要曝光类别: " + ", ".join(missing))
            continue
        denominator = sum(counts[category] for category in needed)
        if denominator == 0:
            id_reasons[segment_id].add("触达率分母为零")
            continue
        sp_only = counts[SP_ONLY]
        dsp_only = counts[DSP_ONLY] if has_dsp else None
        both = counts[BOTH] if has_dsp else None
        sp_exposed = sp_only + (both if both is not None else 0)
        combined = sp_only + dsp_only + both if has_dsp else None
        ranked.append({
            "id": segment_id,
            "name": group[0]["row"]["segment_name"],
            "sp_exposed": sp_exposed,
            "total": denominator,
            "sp_rate": sp_exposed / denominator,
            "dsp_only_rate": dsp_only / denominator if has_dsp else None,
            "both_rate": both / denominator if has_dsp else None,
            "combined_rate": combined / denominator if has_dsp else None,
            "rank_rate": (combined if has_dsp else sp_exposed) / denominator,
        })
    if not ranked:
        raise InputError("隔离问题数据后，没有可计算触达率的人群。")
    ranked.sort(key=lambda item: (-item["rank_rate"], -item["sp_exposed"], item["id"]))
    for rank, item in enumerate(ranked, 1):
        item["rank"] = rank
    issues = []
    accepted_rows = 0
    for record in records:
        segment_id = record["row"]["segment_id"]
        reasons = record["reasons"] | id_reasons[segment_id] if segment_id else record["reasons"]
        if reasons:
            issues.append({**record, "reasons": sorted(reasons)})
        else:
            accepted_rows += 1
    return {
        "sha256": hashlib.sha256(raw).hexdigest(),
        "header": header,
        "rows_accepted": accepted_rows,
        "rows_excluded": len(issues),
        "audiences_excluded": len([key for key, reasons in id_reasons.items() if reasons]),
        "blank_rows_excluded": len([x for x in issues if not x["row"]["segment_id"]]),
        "categories_present": [c for c in CATEGORIES if c in present],
        "mode": "four-category" if has_dsp else "sponsored-ads-only",
        "ranked": ranked,
        "issues": issues,
    }


def inspection(result: dict) -> dict:
    return {
        "status": "valid",
        "source_sha256": result["sha256"],
        "mode": result["mode"],
        "categories_present": result["categories_present"],
        "rows_accepted": result["rows_accepted"],
        "audiences_ranked": len(result["ranked"]),
        "audiences_excluded": result["audiences_excluded"],
        "rows_excluded": result["rows_excluded"],
        "blank_rows_excluded": result["blank_rows_excluded"],
        "top_audiences": [
            {"rank": x["rank"], "segment_id": x["id"], "rate": x["rank_rate"]}
            for x in result["ranked"][:10]
        ],
    }


def build_html(result: dict) -> str:
    template_bytes = TEMPLATE.read_bytes()
    if hashlib.sha256(template_bytes).hexdigest() != TEMPLATE_SHA256:
        raise ValueError("包内看板母版 SHA-256 不匹配，停止生成。")
    template = template_bytes.decode("utf-8")
    expected = ("__ROWS__", "__DATA__", "__HAS_DSP__", "__RANK_NOTE__",
                "__FORMULA_NOTE__", "__TOTAL__", "__DEFAULT_COUNT__",
                "__BLANK_NOTE__", "__INCOMPLETE_NOTE__")
    if any(template.count(token) != 1 for token in expected):
        raise ValueError("包内看板模板的占位符不完整或重复。")
    has_dsp = result["mode"] == "four-category"
    audiences = result["ranked"]

    def rate_cell(rate: float | None, label: str, heat: bool = False, tone: str = "") -> str:
        if rate is None:
            return '<td class="missing" title="当前数据未提供该曝光类别">—</td>'
        css = (f' class="heat heat-{min(5, max(1, int(rate * 100)))}"'
               if heat else f' class="metric {tone}"')
        return f'<td{css} title="{escape(label)}">{rate * 100:.2f}%</td>'

    rows = []
    for item in result["ranked"][:10]:
        rows.append(
            f'<tr><th scope="row" class="rank">{item["rank"]}</th>'
            f'<td class="name"><strong>{escape(item["name"])}</strong>'
            f'<small>人群 ID：{escape(item["id"])}</small></td>'
            + rate_cell(item["sp_rate"], "Sponsored Ads 触达（含共同曝光）", not has_dsp)
            + rate_cell(item["dsp_only_rate"], DSP_ONLY, tone="metric-dsp")
            + rate_cell(item["both_rate"], BOTH, tone="metric-overlap")
            + rate_cell(item["combined_rate"], "两类广告合并触达", has_dsp)
            + f'<td class="num">{item["sp_exposed"]:,}</td>'
            f'<td class="num">{item["total"]:,}</td></tr>'
        )
    data = [[x["rank"], x["id"], x["name"], x["sp_rate"], x["dsp_only_rate"],
             x["both_rate"], x["combined_rate"], x["sp_exposed"], x["total"]]
            for x in audiences]
    embedded = json.dumps(data, ensure_ascii=True, separators=(",", ":"))
    embedded = embedded.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    rank_note = ("按当前数据的合并触达率从高到低排序" if has_dsp else
                 "按当前数据的 Sponsored Ads 触达率从高到低排序")
    formula_note = (
        "分母 = 仅 Sponsored Ads + 仅 DSP + 共同曝光 + 未曝光；Sponsored Ads 触达率包含共同曝光，合并触达率 = Sponsored Ads 触达率 + 仅 DSP 触达率。"
        if has_dsp else
        "当前文件只有 Exposed - Sp. Ads 与 Not Exposed；Sponsored Ads 触达率 = Exposed - Sp. Ads ÷ 两类计数之和。"
    )
    excluded = result["rows_excluded"]
    replacements = {
        "__ROWS__": "".join(rows),
        "__DATA__": embedded,
        "__HAS_DSP__": "true" if has_dsp else "false",
        "__RANK_NOTE__": rank_note,
        "__FORMULA_NOTE__": formula_note,
        "__TOTAL__": f"{len(audiences):,}",
        "__DEFAULT_COUNT__": str(min(10, len(result["ranked"]))),
        "__BLANK_NOTE__": f"<p>已隔离 {excluded} 条问题记录；详情见同步生成的问题数据记录 CSV。</p>" if excluded else "",
        "__INCOMPLETE_NOTE__": "",
    }
    pattern = re.compile("|".join(re.escape(token) for token in replacements))
    return pattern.sub(lambda match: replacements[match.group()], template)


def build_issues_csv(result: dict) -> str:
    """Keep each excluded source record, with spreadsheet-safe display cells."""
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["source_record", "source_line", "problem_reasons", *result["header"],
                     "raw_row_json"])
    for issue in result["issues"]:
        cells = issue["cells"]
        safe_cells = [("'" + cell if cell.lstrip().startswith(("=", "+", "-", "@")) else cell)
                      for cell in cells[:len(result["header"])]]
        safe_cells += [""] * (len(result["header"]) - len(safe_cells))
        writer.writerow([issue["record_number"], issue["source_line"],
                         "; ".join(issue["reasons"]), *safe_cells,
                         json.dumps(cells, ensure_ascii=False)])
    return output.getvalue()


def main() -> int:
    parser = argparse.ArgumentParser(description="跨境吴老师 AMC 目标人群触达率看板")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("inspect", "build"):
        command = commands.add_parser(name)
        command.add_argument("--input", required=True, type=Path, help="本次上传的 UTF-8 CSV")
        if name == "build":
            command.add_argument("--output", required=True, type=Path, help="新 HTML 文件路径")
            command.add_argument("--issues-output", required=True, type=Path,
                                 help="新问题数据记录 CSV 文件路径")
    args = parser.parse_args()
    try:
        result = read_csv(args.input)
        report = inspection(result)
        if args.command == "build":
            output = args.output
            issues_output = args.issues_output
            if len({output.resolve(), issues_output.resolve(), args.input.resolve()}) != 3:
                raise InputError("输入、看板输出和问题数据记录输出必须是三个不同路径。")
            if output.exists() or issues_output.exists():
                raise FileExistsError("输出文件已存在；请使用新的看板和问题数据记录路径。")
            html = build_html(result)
            issues_csv = build_issues_csv(result)
            output.parent.mkdir(parents=True, exist_ok=True)
            issues_output.parent.mkdir(parents=True, exist_ok=True)
            created = []
            try:
                with output.open("x", encoding="utf-8") as handle:
                    created.append(output)
                    handle.write(html)
                with issues_output.open("x", encoding="utf-8-sig", newline="") as handle:
                    created.append(issues_output)
                    handle.write(issues_csv)
            except (OSError, FileExistsError):
                for path in created:
                    path.unlink(missing_ok=True)
                raise
            report["output"] = str(output.resolve())
            report["issues_output"] = str(issues_output.resolve())
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    except (InputError, FileExistsError, OSError, ValueError) as exc:
        print(json.dumps({"status": "invalid", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
