"""主审侧只读调度。用法 python next_training.py 本轮调度.json。仅选择训练动作。"""
import json
import sys
from pathlib import Path

STEPS = ("横向比较", "专项训练", "故障注入", "回归测试", "整模复测", "迁移验证")
LEVELS = ("关键", "重要", "一般")


def automation_action(item):
    """只校验主审填报的证据索引，实际工程结果由主审复核。"""
    record = item.get("自动化") or {}
    if not isinstance(record, dict):
        raise ValueError("自动化应为判定与证据对象")

    def present(key):
        value = record.get(key)
        return isinstance(value, str) and bool(value.strip())

    mode = record.get("判定")
    if not present("依据") or mode not in ("可编程", "条件不足", "工程判断"):
        return "评估自动化可行性"
    if mode == "条件不足":
        return "补齐条件并重评"
    if mode == "工程判断":
        return None if present("复核方法") else "明确工程复核方法"
    if "横向比较" not in item["已核"]:
        return None
    if not present("程序"):
        return "编写或复用检查程序"
    if "回归测试" in item["已核"] and not all(
        present(key) for key in ("故障检出", "正常对照", "修复通过")
    ):
        return "补验检查程序正反例及修复件"
    return None


def choose(state):
    status = state["状态"]
    if status in ("暂停", "在途", "待评审"):
        return {"暂停": "保持暂停", "在途": "核对原任务并续接", "待评审": "先评审归档"}[status]
    if status != "就绪" or type(state["只练旧题"]) is not bool or not state["项目"]:
        raise ValueError("核对调度状态、旧题限制及项目")
    risks = state["能力"]
    if not isinstance(risks, list):
        raise ValueError("能力须为列表")
    if not risks:
        return "核对旧题复盘" if state["只练旧题"] else "整模训练建立基线"
    choices, blocked = [], []
    for order, item in enumerate(risks):
        name, failures, proof = item["名称"], item["失效卷"], item["已核"]
        if not name or not item["依据"] or not isinstance(failures, list) or not isinstance(proof, dict):
            raise ValueError("缺能力、依据、失效卷或已核证据")
        if not all(isinstance(x, str) and x.strip() for x in failures):
            raise ValueError("失效卷须用唯一卷号")
        count = len(set(failures))
        level = LEVELS.index(item["级别"])
        if set(proof) - set(STEPS) or not all(isinstance(x, str) and x.strip() for x in proof.values()):
            raise ValueError("核对已核阶段及证据")
        remaining = [step for step in STEPS if step not in proof]
        if item.get("先查漏检") and "故障注入" in remaining and "横向比较" in proof:
            remaining.remove("故障注入")
            remaining.insert(0, "故障注入")
        action = automation_action(item)
        if item.get("受阻") and action != "评估自动化可行性":
            blocked.append(name)
            continue
        if not remaining and not action:
            continue
        if remaining and any(done in proof for done in STEPS[max(3, STEPS.index(remaining[0]) + 1):]):
            raise ValueError("缺前序验证，复查关联结果是否仍有效")
        step = action or remaining[0]
        # 先处理关键复发，再处理同等级单次失效。整模复测合并本轮就绪的专项。
        phase = 0 if action else max(0, STEPS.index(step) - 3)
        rank = (phase, level, count < 2, -count, order)
        choices.append((rank, step, name))
    if not choices:
        if blocked:
            return "复核阻塞与替代证据，禁止发布"
        return "核对旧题稳定性和差异核销，禁止派新题" if state["只练旧题"] else "核对发布证据，禁止自动写入"
    _, step, name = min(choices)
    if step == "迁移验证" and blocked:
        return "复核阻塞与替代证据，禁止发布"
    if step == "迁移验证" and state["只练旧题"]:
        return "核对旧题稳定性和差异核销，禁止派新题"
    if step == "整模复测":
        name = "、".join(n for _, s, n in choices if s == step)
    return f"{step} · {name}"


if __name__ == "__main__":
    path = Path(sys.argv[1])
    if path.name == "阶段状态":
        from stage_training import current, plan
        print(json.dumps(plan(current(path.resolve()), path.resolve()), ensure_ascii=False, indent=2))
    else:
        print(choose(json.loads(path.read_text(encoding="utf-8-sig"))))
