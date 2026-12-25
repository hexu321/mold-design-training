"""检查锁稿清单。用法：python check_delivery.py 输出目录 输入目录。仍须重开两份 CAD 文件对版。"""
from pathlib import Path
import csv
import hashlib
import json
import sys


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_experience(output, source, seen):
    report = output / "纠错经验执行记录.csv"
    if report not in seen:
        raise ValueError("锁稿缺纠错经验执行记录")
    folder = source / "knowledge/mistakes"
    expected = {p.relative_to(folder).as_posix(): digest(p)
                for p in folder.glob("*/*.md") if p.stem == p.parent.name}
    with report.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.reader(stream)
        if next(rows, []) != "条目,正文SHA256,阅读,适用性,触发特征或排除依据,执行,结果,检查与修复,证据文件".split(","):
            raise ValueError("纠错经验执行记录表头错误")
        for row in rows:
            if len(row) != 9 or not all(x.strip() for x in row):
                raise ValueError(f"纠错经验记录第 {rows.line_num} 行缺项或列数错误")
            name, sha, read, applies, _, ran, result, _, evidence = row
            if expected.pop(name, None) != sha:
                raise ValueError(f"经验条目重复、未知或版本不符 {name}")
            if read not in {"已读", "未读"} or applies not in {"适用", "不适用", "待定"}:
                raise ValueError(f"阅读或适用性状态错误 {name}")
            if applies == "不适用":
                valid = read == "已读" and ran == result == "不适用"
            else:
                valid = (ran in {"已执行", "未执行"} and
                         (result == "未验证" or (read == "已读" and applies == "适用"
                          and ran == "已执行" and result in {"通过", "失败"})))
            if not valid:
                raise ValueError(f"经验执行与结果矛盾 {name}")
            rel = Path(evidence)
            if rel.anchor or ".." in rel.parts or output / rel not in seen or output / rel == report:
                raise ValueError(f"经验记录缺锁稿证据 {name}")
    if expected:
        raise ValueError(f"经验记录漏项 {sorted(expected)}")


def check(output, source):
    output, source = output.resolve(), source.resolve()
    if not source.is_dir() or not output.is_dir() or output.is_relative_to(source) or source.is_relative_to(output):
        raise ValueError("须提供独立的输出和冻结输入目录")
    lock = output / "锁稿.json"
    if lock.is_symlink():
        raise ValueError("锁稿清单不能是链接")
    data = json.loads(lock.read_text(encoding="utf-8-sig"))
    if len(data["files"]) != data["count"]:
        raise ValueError("文件数量不一致")
    seen, found = set(), set()
    inputs = {digest(f) for f in source.rglob("*") if f.is_file()
              and f.suffix.lower() in {".stp", ".step", ".dwg", ".dxf"}}
    for row in data["files"]:
        rel = Path(row["path"])
        path = output / rel
        resolved = path.resolve()
        if (not row["path"] or rel.anchor or ".." in rel.parts or path.is_symlink()
                or not resolved.is_relative_to(output) or resolved == lock
                or resolved in seen or not path.is_file()):
            raise ValueError(f"非法、重复或缺失项 {rel}")
        seen.add(resolved)
        if path.stat().st_size != row["bytes"] or digest(path) != row["sha256"]:
            raise ValueError(f"文件变动 {rel}")
        ext = path.suffix.lower()
        if ext not in {".stp", ".dxf", ".dwg"}:
            continue
        if not row["bytes"] or row["sha256"] in inputs:
            raise ValueError(f"空文件或原始输入副本 {rel}")
        with path.open("rb") as stream:
            head = stream.read(256).lstrip()
        if ext == ".stp" and not head.startswith(b"ISO-10303-21;"):
            raise ValueError(f"STEP 文件头异常 {rel}")
        if ext == ".dwg" and not head.startswith(b"AC10"):
            raise ValueError(f"DWG 文件头异常 {rel}")
        if ext == ".dxf" and (head.startswith(b"%PDF") or head.startswith(b"ISO-10303-21;")):
            raise ValueError(f"DXF 文件头异常 {rel}")
        found.add(ext)
    # 旧卷按当时冻结的发题模板复核，不向历史交付追补新表。
    assignment = source / "skills/mold-design-training/references/assignment.md"
    if not assignment.is_file() or "纠错经验执行记录.csv" in assignment.read_text(encoding="utf-8-sig"):
        check_experience(output, source, seen)
    if ".stp" not in found or not found.intersection({".dxf", ".dwg"}):
        raise ValueError("须同时包含整模 .stp 和可编辑模具装配图 .dxf 或 .dwg")


if __name__ == "__main__":
    check(Path(sys.argv[1]), Path(sys.argv[2]))
    print("清单初筛通过，仍须独立回读整模和 CAD 装配图并核对同版。")
