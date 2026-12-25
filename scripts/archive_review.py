"""主审在项目实例目录完成评审后运行。仅归档复盘，不复制模型。"""
from pathlib import Path
from hashlib import sha256
from urllib.parse import quote
import sys


def archive(folder):
    run = folder.resolve(strict=True)
    batch, answers, project, group, base = list(run.parents)[:5]
    if answers.name != "子代理答卷" or group.name not in ("训练项目", "测试题"):
        raise ValueError("请给出本项目的子代理答卷/批次/实例目录")
    src = run / "错误复盘.md"
    if not (run / "教师评审.md").is_file() or src.resolve() != src or not src.is_file():
        raise ValueError("缺少教师评审或原始复盘")
    data = src.read_bytes()
    if not data.decode("utf-8-sig").strip():
        raise ValueError("复盘为空")
    root = base / "knowledge/mistakes/错误复盘"
    dst = root / project.name / batch.name / run.name / src.name
    index = root / "错误复盘目录.md"
    if dst.resolve() != dst or index.resolve() != index:
        raise ValueError("复盘库含重定向路径")
    dst.parent.mkdir(exist_ok=True, parents=True)
    if not dst.exists():
        with dst.open("xb") as stream:
            stream.write(data)
    if dst.read_bytes() != data:
        raise ValueError("同一实例已存不同的复盘，先核实版本，不覆盖")
    label = f"{project.name} · {batch.name} · {run.name}"
    line = f"- [{label}]({quote(dst.relative_to(root).as_posix())}) · [项目评审]({(run / '教师评审.md').as_uri()})"
    if not index.exists():
        with index.open("x", encoding="utf-8") as stream:
            stream.write("# 错误复盘目录\n\n仅供主审。含题目及结案信息，禁止加入盲做快照。\n\n")
    if line not in index.read_text(encoding="utf-8").splitlines():
        with index.open("a", encoding="utf-8") as stream:
            stream.write(line + "\n")
    if index.read_text(encoding="utf-8").splitlines().count(line) != 1 or src.read_bytes() != data:
        raise ValueError("来源或索引发生变化，需复查")
    print(dst, sha256(data).hexdigest())


if __name__ == "__main__":
    archive(Path(sys.argv[1]))
