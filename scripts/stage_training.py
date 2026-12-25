"""主审单模分阶段调度。只读查询或提交一条有序事件，不启动代理。"""
import json
import os
import sys
import tempfile
from copy import deepcopy
from pathlib import Path

from review_training import digest, read, require, provenance

STAGES = ("需求与输入", "产品与DFM", "开模与分型", "倒扣与抽芯", "排位与模架",
          "型芯型腔与镶件", "浇注", "冷却", "顶出与复位", "导向定位与锁紧",
          "运动干涉与结构", "成型分析", "整模STP与CAD", "整模验收")
N = len(STAGES)


def where(folder):
    project, auto, batch, ev, base = folder.parents[:5]
    require(folder.name == "阶段状态" and auto.name == "自主训练" and ev.name == "evaluations",
            "使用 evaluations/批次/自主训练/项目/阶段状态")
    runs = base / "训练项目" / project.name / "子代理答卷" / batch.name
    return base, runs


def evidence(root, name):
    p = root / name
    require(p.resolve(strict=True) == p and p.is_relative_to(root) and p.is_file()
            and p.stat().st_size > 0, "证据缺失或越界")
    return digest(p)


def manifest(root):
    require(root.is_dir() and root.resolve() == root, "目录不存在或重定向")
    files = {}
    for p in root.rglob("*"):
        require(p.resolve() == p, "禁止重定向")
        if p.is_file():
            key = p.relative_to(root).as_posix()
            files[key] = evidence(root, key)
    require(files, "空目录不能作凭据")
    return files


def checkpoint(runs, item):
    return runs / item["实例"] / "交接" / str(item["阶段"])


def rollback(s, start):
    require(type(start) is int and 1 <= start <= N, "回退阶段越界")
    for i in range(start - 1, N):
        s["连续"][i] = 0
    del s["冻结"][start-1:]
    s["考试"] = []


def plan(s, folder=None):
    if not s:
        return {"序": 0, "状态": "未建档"}
    mode = s["状态"]
    count = len(s["冻结"])
    exam = count == N
    start = 1 if exam else count + 1
    out = {k:s[k] for k in ("序", "状态", "阈值", "连续")}
    out.update(冻结至=count, 同版考试通过=len(s["考试"]))
    if mode == "就绪":
        out.update(下一轮="从零考试" if exam else "分段练习", 起点=start,
                   阶段名=STAGES[start-1], 交接=None if exam or not count else s["冻结"][-1])
        if folder and out["交接"]:
            item = out["交接"]
            try:
                files = manifest(checkpoint(where(folder)[1],item))
                require(files == item["清单"], "交接包变更")
            except (OSError, ValueError) as exc:
                return dict(序=s["序"], 状态="交接异常，禁止派题", 核查阶段=count, 原因=str(exc))
    elif "本轮" in s:
        out["本轮"] = s["本轮"]
    return out


def start(s, e, runs):
    p = plan(s)
    ident, agent = e["实例"], e["agent"]
    require(isinstance(ident,str) and ident.strip() and Path(ident).name == ident
            and ident not in (".","..") and isinstance(agent,str) and agent.strip(), "实例或会话无效")
    require(ident.casefold() not in {v.casefold() for v in s["已用"]} and agent not in s["已用"].values(), "禁止重复实例或会话")
    run = runs / ident
    require(run.resolve()==run, "实例路径越界或重定向")
    dispatch = read(run / "调度核验.json")
    require(dispatch["agent"] == agent and dispatch["fork_context"] is False
            and dispatch["model"] == "gpt-6.3-astra" and dispatch["reasoning_effort"] == "high"
            and e["无提示"] is True, "发题条件不符")
    inp = manifest(run / "input")
    require(read(run/"输入清单.json") == inp and dispatch["输入"] == digest(run/"输入清单.json"),
            "输入清单与实际题面不符")
    incoming = {k.split("/",1)[1]:v for k,v in inp.items() if k.startswith("阶段成果/")}
    item = p["交接"]
    if item:
        require(manifest(checkpoint(runs,item)) == item["清单"] == incoming, "冻结成果缺失、变更或混入其他内容")
    else:
        require(not incoming, "从头训练或考试禁止传入阶段成果")
    raw = {k:v for k,v in inp.items() if not k.startswith(("阶段成果/","skills/","knowledge/"))}
    require(raw and s.setdefault("题面",raw) == raw, "原始题面有变，另开版本")
    versions = {k:v for k,v in inp.items() if k.startswith(("skills/","knowledge/"))}
    require(any(k.startswith("skills/") for k in versions), "缺获准 Skill 快照")
    if "版本" in s and s["版本"] != versions:
        first = e["影响起点"]
        require(type(first) is int and 1 <= first <= N+1 and e["变更依据"].strip(),
                "版本变化须说明最早受影响阶段")
        require(not any(s["连续"][first-1:]), "先回退受影响的阶段再发题")
    s["版本"] = versions
    s["已用"][ident] = agent
    s["本轮"] = dict(实例=ident, agent=agent, 类型=p["下一轮"], 当前=p["起点"],
                     调度=digest(run/"调度核验.json"), 输入=dispatch["输入"])
    s["状态"] = "执行中"


def advance(s, e, folder):
    base, runs = where(folder)
    action = e["动作"]
    require(type(e["序"]) is int and e["序"] == s.get("序",0)+1, "重复或乱序事件")
    if not s:
        threshold = e.get("阈值",3)
        require(action=="建档" and type(threshold) is int and threshold>=1, "请先建档，阈值须为正整数")
        return dict(序=1, 状态="就绪", 阈值=threshold, 连续=[0]*N, 冻结=[], 已用={}, 考试=[], 主件=[])
    s = deepcopy(s)
    s["序"] = e["序"]
    mode = s["状态"]
    if action=="暂停" and mode not in ("暂停","已完成"):
        s["恢复至"],s["状态"] = mode,"暂停"
    elif action=="恢复" and mode=="暂停":
        s["状态"] = s.pop("恢复至")
    elif action=="回退" and mode in ("就绪","已完成"):
        require(e["依据"].strip(), "缺变更或退化依据")
        rollback(s,e["阶段"])
        s["状态"]="就绪"
    elif mode=="就绪" and action=="开始":
        start(s,e,runs)
    else:
        require(mode in ("执行中","待修复","待补证","待归档","待核分"), "当前状态不能执行该动作")
        r = s["本轮"]
        require(e["实例"] == r["实例"], "串卷")
        run = runs / r["实例"]
        n = r["当前"]
        if action in ("首错","未判") and mode in ("执行中","待核分","待归档"):
            require(type(e["阶段"]) is int and e["阶段"]==n, "检测位置与当前阶段不符")
            root = e.get("根因阶段",n)
            require(1 <= root <= n, "不能回退到未执行阶段")
            e["证据摘要"] = evidence(run,e["证据"])
            rollback(s,root)
            r["回退至"] = root
            s["状态"] = "待修复" if action=="首错" else "待补证"
        elif action=="通过" and mode=="执行中":
            require(type(e["阶段"]) is int and e["阶段"]==n and e["首次通过"] is True, "不得跳关或用重试记通过")
            require(digest(run/"调度核验.json")==r["调度"] and digest(run/"输入清单.json")==r["输入"],
                    "在途调度或输入版本变化")
            e["证据摘要"] = evidence(run,e["证据"])
            require(e["证据摘要"] not in s.setdefault("已计评审",{}).setdefault(str(n),[]),
                    "不能复用旧实例阶段评审")
            s["已计评审"][str(n)].append(e["证据摘要"])
            require(e["证据摘要"] not in r.setdefault("已核",[]), "不得跨阶段重复使用同一评审")
            r["已核"].append(e["证据摘要"])
            exam = r["类型"]=="从零考试"
            if not exam:
                s["连续"][n-1] += 1
                if s["连续"][n-1] == s["阈值"]:
                    require(len(s["冻结"]) == n-1 and e["交接已审"] is True, "只能冻结已审连续前缀")
                    item = dict(实例=r["实例"], 阶段=n)
                    item["清单"] = manifest(checkpoint(runs,item))
                    s["冻结"].append(item)
            if n == N:
                s["状态"] = "待核分" if exam else "待归档"
            else:
                r["当前"] += 1
        elif action=="核分" and mode=="待核分":
            t = e["核验"]
            require(t["id"]==r["实例"] and t["agent"]==r["agent"] and t["project"]==runs.parents[1].name
                    and e["工程通过"] is True, "整模核验不符")
            parts = set(s["主件"])
            review,version,eligible = provenance(base,t,parts)
            require(eligible and review==run/"教师评审.md" and digest(run/"调度核验.json")==r["调度"],
                    "未取得本卷独立资格")
            if s["考试"] and s["考试"][-1]!=version:
                s["考试"]=[]
            r["核分评审"]=digest(review)
            s["考试"].append(version)
            s["主件"]=sorted(parts)
            s["状态"]="待归档"
        elif action=="归档" and mode in ("待修复","待补证","待归档"):
            require(e["已关闭"] is True, "先关闭旧实例")
            archive = base/"knowledge/mistakes/错误复盘"/runs.parents[1].name/runs.name/run.name
            e["评审摘要"]=evidence(run,"教师评审.md")
            require(r.get("核分评审",e["评审摘要"])==e["评审摘要"], "核分后评审有变")
            e["复盘摘要"]=evidence(run,"错误复盘.md")
            index = (archive.parents[2]/"错误复盘目录.md").read_text(encoding="utf-8-sig")
            require(index.count((run/"教师评审.md").as_uri())==1, "缺复盘索引或索引重复")
            require(evidence(archive,"错误复盘.md")==e["复盘摘要"], "错误集未同步")
            if mode in ("待修复","待补证"):
                e["改进摘要"]=evidence(run,e["改进证据"])
                require(e["改进摘要"]!=e["复盘摘要"],"需另附修复或补证记录")
            if mode=="待归档":
                require(manifest(run/"input")==read(run/"输入清单.json")
                        and digest(run/"输入清单.json")==r["输入"],"本轮题面变动，先查首错")
            s["状态"]="已完成" if len(s["考试"])>=2 else "就绪"
            del s["本轮"]
        else:
            raise ValueError("当前状态不能执行该动作")
    return s


def current(folder):
    where(folder)
    files = sorted(folder.glob("*.json"))
    if not files:
        return {}
    require(all(p.name==f"{i:06}.json" for i,p in enumerate(files,1)), "流水编号异常")
    s = read(files[-1])["状态快照"]
    require(s["序"]==len(files), "状态序号不符")
    return s


def submit(folder,event):
    state = advance(current(folder),event,folder)
    folder.mkdir(parents=True,exist_ok=True)
    output = folder/f"{state['序']:06}.json"
    record = dict(事件=event, 状态快照=state)
    with tempfile.NamedTemporaryFile(dir=folder,mode="w",encoding="utf8",delete=False) as tmp:
        json.dump(record,tmp,ensure_ascii=False,indent=2)
    try:
        require(read(Path(tmp.name))==record, "写入核验失败")
        os.link(tmp.name,output)  # 原子独占发布，禁止覆盖并发写入。
    finally:
        Path(tmp.name).unlink()
    require(read(output)==record,"流水回读失败")
    return state


if __name__=="__main__":
    folder=Path(sys.argv[1]).resolve()
    require(len(sys.argv) in (2,3),"用法 stage_training.py 状态目录 [单条事件.json]")
    state=submit(folder,read(Path(sys.argv[2]))) if len(sys.argv)==3 else current(folder)
    print(json.dumps(plan(state, folder),ensure_ascii=False,indent=2))
