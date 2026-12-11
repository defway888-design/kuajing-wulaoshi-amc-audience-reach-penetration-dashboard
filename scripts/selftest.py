"""Synthetic data-contract tests; no customer data is bundled."""

from __future__ import annotations

import csv
import importlib.util
import io
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).with_name("audience_reach_dashboard.py")
SPEC = importlib.util.spec_from_file_location("audience_reach_dashboard", SCRIPT)
assert SPEC and SPEC.loader
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


def write_csv(path: Path, rows: list[list[str]], header: list[str] | None = None) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header or ["exposure", "segment_id", "segment_name", "user_count"])
        writer.writerows(rows)


def cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)


def run() -> None:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        source = root / "upload.csv"
        output = root / "dashboard.html"
        issues_output = root / "issues.csv"
        rows = [
            [module.SP_ONLY, "A", "Audience A", "3"],
            [module.UNEXPOSED, "A", "Audience A", "1"],
            [module.SP_ONLY, "B", "Audience B", "1"],
            [module.UNEXPOSED, "B", "Audience B", "3"],
            [module.SP_ONLY, "C", "Incomplete", "2"],
            [module.SP_ONLY, "D", "Duplicate", "2"],
            [module.SP_ONLY, "D", "Duplicate", "2"],
            [module.UNEXPOSED, "D", "Duplicate", "1"],
            [module.SP_ONLY, "E", "Original", "2"],
            [module.UNEXPOSED, "E", "Changed", "1"],
            [module.SP_ONLY, "F", "Invalid count", "-1"],
            [module.UNEXPOSED, "F", "Invalid count", "1"],
            ["Unknown exposure", "G", "Unknown", "1"],
            [module.UNEXPOSED, "G", "Unknown", "1"],
            [module.SP_ONLY, "H", "Zero total", "0"],
            [module.UNEXPOSED, "H", "Zero total", "0"],
            [module.SP_ONLY, "I", "", "1"],
            [module.UNEXPOSED, "I", "No name", "1"],
            [module.SP_ONLY, "J", "Bad width", "1", "extra"],
            [module.UNEXPOSED, "J", "Bad width", "1"],
            [module.SP_ONLY, "", "", "1"],
            [module.SP_ONLY, "", "=1+1", "1"],
            [module.SP_ONLY, "K", "=SUM(1,2)", "1"],
            [module.UNEXPOSED, "K", "=SUM(1,2)", "1"],
        ]
        write_csv(source, rows)
        result = module.read_csv(source)
        assert result["mode"] == "sponsored-ads-only"
        assert [x["id"] for x in result["ranked"]] == ["A", "K", "B"]
        assert result["ranked"][0]["sp_rate"] == 0.75
        assert result["ranked"][0]["combined_rate"] is None
        assert result["audiences_excluded"] == 8
        assert result["rows_excluded"] == 18
        assert result["blank_rows_excluded"] == 2
        assert result["rows_accepted"] == 6
        issue_rows = list(csv.DictReader(io.StringIO(module.build_issues_csv(result))))
        assert len(issue_rows) == 18
        assert {r["segment_id"] for r in issue_rows if r["segment_id"]} == set("CDEFGHIJ")
        assert all("同一ID曝光类别重复" in r["problem_reasons"] for r in issue_rows if r["segment_id"] == "D")
        assert all("同一ID人群名称冲突" in r["problem_reasons"] for r in issue_rows if r["segment_id"] == "E")
        assert any("列数与表头不一致" in r["problem_reasons"] and "extra" in r["raw_row_json"]
                   for r in issue_rows)
        assert any(r["segment_name"] == "'=1+1" and "=1+1" in r["raw_row_json"]
                   for r in issue_rows)
        assert all(r["source_record"] and r["source_line"] for r in issue_rows)
        html = module.build_html(result)
        assert "显示 3 / 3 人群" in html
        assert "75.00%" in html and "Incomplete" not in html
        assert "Reach penetration within target audience广告触达人群率看板" in html
        assert "data:image/jpeg;base64," in html
        assert not re.search(r"[A-Za-z]:[\\/]", html)
        assert "__ROWS__" not in html and "__DATA__" not in html
        assert "前50人群" in html and "前100人群" in html and "全部人群" in html
        assert "下载当前筛选 CSV" in html

        inspected = cli("inspect", "--input", str(source))
        assert inspected.returncode == 0, inspected.stderr
        report = json.loads(inspected.stdout)
        assert report["status"] == "valid" and report["audiences_ranked"] == 3
        assert report["rows_excluded"] == 18
        assert not output.exists() and not issues_output.exists(), "inspect must be read-only"
        built = cli("build", "--input", str(source), "--output", str(output),
                    "--issues-output", str(issues_output))
        assert built.returncode == 0, built.stderr
        build_report = json.loads(built.stdout)
        assert build_report["source_sha256"] == report["source_sha256"]
        assert output.is_file() and issues_output.is_file()
        assert issues_output.read_bytes().startswith(b"\xef\xbb\xbf")
        with issues_output.open(encoding="utf-8-sig", newline="") as handle:
            assert len(list(csv.DictReader(handle))) == 18
        assert cli("build", "--input", str(source), "--output", str(output),
                   "--issues-output", str(issues_output)).returncode != 0

        full = [[category, "Z", "Audience Z", count] for category, count in (
            (module.SP_ONLY, "20"), (module.DSP_ONLY, "10"),
            (module.BOTH, "5"), (module.UNEXPOSED, "65"))]
        write_csv(source, full + [[module.SP_ONLY, "Q", "Missing DSP", "1"],
                                  [module.UNEXPOSED, "Q", "Missing DSP", "2"]])
        result = module.read_csv(source)
        top = result["ranked"][0]
        assert result["mode"] == "four-category"
        assert top["total"] == 100 and top["sp_exposed"] == 25
        assert top["sp_rate"] == 0.25 and top["dsp_only_rate"] == 0.10
        assert top["both_rate"] == 0.05 and top["combined_rate"] == 0.35
        assert result["audiences_excluded"] == 1 and result["rows_excluded"] == 2
        assert "35.00%" in module.build_html(result)

        write_csv(source, full)
        clean = module.read_csv(source)
        assert clean["rows_excluded"] == 0
        assert len(list(csv.DictReader(io.StringIO(module.build_issues_csv(clean))))) == 0

        write_csv(source, [[module.SP_ONLY, "A", "A", "3"],
                           [module.UNEXPOSED, "A", "A", "1"],
                           [module.DSP_ONLY, "B", "B", "no-count"]])
        assert module.read_csv(source)["mode"] == "sponsored-ads-only"

        write_csv(source, [[module.SP_ONLY, "A", "A", "1"]],
                  ["exposure", "segment_id", "segment_name", "wrong"])
        assert "缺少必需字段" in cli("inspect", "--input", str(source)).stderr
        write_csv(source, [["Other", "A", "A", "1"]])
        assert "没有可计算触达率的人群" in cli("inspect", "--input", str(source)).stderr
        source.write_bytes(b"\xff\xfe")
        assert "UTF-8" in cli("inspect", "--input", str(source)).stderr
        source.write_bytes(b'exposure,segment_id,segment_name,user_count\n"bad')
        assert "CSV 引号或分隔符格式错误" in cli("inspect", "--input", str(source)).stderr
    print("selftest: PASS")


if __name__ == "__main__":
    run()
