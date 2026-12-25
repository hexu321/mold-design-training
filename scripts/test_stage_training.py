"""只在临时训练树中验证状态和证据约束，不调用 CAD 或启动代理。"""
import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import stage_training as st
from archive_review import archive


def write(p, value):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(value if isinstance(value,str) else json.dumps(value), encoding="utf8")


class StageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.folder = self.base/"evaluations/b/自主训练/模具/阶段状态"
        self.runs = st.where(self.folder)[1]
        self.s = {}
        self.event("建档")

    def event(self, action, **args):
        event = dict(序=self.s.get("序",0)+1, 动作=action, **args)
        self.s = st.submit(self.folder, event)
        self.assertEqual(self.s,st.current(self.folder))

    def begin(self, name, agent=None, extra=False, skill="v1", **kw):
        self.d = self.runs/name
        inp=self.d/"input"
        write(inp/"题目/输入","raw")
        write(inp/"skills/工作流",skill)
        handoff = st.plan(self.s).get("交接")
        if handoff:
            shutil.copytree(st.checkpoint(self.runs,handoff),inp/"阶段成果",dirs_exist_ok=True)
        if extra:
            write(inp/"阶段成果/不该发","unexpected")
        write(self.d/"输入清单.json",st.manifest(inp))
        agent=agent or "agent-"+name
        write(self.d/"调度核验.json",dict(agent=agent,fork_context=False,model="gpt-6.3-astra",
              reasoning_effort="high",输入=st.digest(self.d/"输入清单.json")))
        self.event("开始",实例=name,agent=agent,无提示=True,**kw)

    def passed(self,n):
        write(self.d/f"交接/{n}/累计成果",f"demo-{n}")
        write(self.d/f"检查{n}",self.d.name+f" evidence {n}")
        self.event("通过",实例=self.d.name,阶段=n,首次通过=True,证据=f"检查{n}",交接已审=True)

    def close(self):
        write(self.d/"教师评审.md","review")
        write(self.d/"错误复盘.md","local summary")
        write(self.d/"补证","correction and check")
        with redirect_stdout(io.StringIO()):
            archive(self.d)
        self.event("归档",实例=self.d.name,已关闭=True,改进证据="补证")

    def fail(self,n,root=None,action="首错"):
        write(self.d/"原判","raw failure")
        self.event(action,实例=self.d.name,阶段=n,根因阶段=root or n,证据="原判")

    def prefix(self):
        for number in range(1,4):
            self.begin(str(number))
            for n in range(1,number+1):
                self.passed(n)
            self.fail(number+1)
            self.close()

    def test_progress_and_rollback(self):
        self.prefix()
        self.assertEqual(self.s["连续"][:4],[3,2,1,0])
        self.assertEqual(st.plan(self.s)["起点"],2)
        self.begin("4")
        self.passed(2)
        self.passed(3)
        self.fail(4,2)
        self.close()
        self.assertEqual(self.s["连续"][:4],[3,0,0,0])
        self.event("回退",阶段=1,依据="分型的根因来自输入理解")
        self.assertEqual(st.plan(self.s)["起点"],1)

    def test_first_error_and_pause(self):
        self.begin("A")
        self.passed(1)
        self.event("暂停")
        with self.assertRaises(ValueError):self.passed(2)
        self.event("恢复")
        self.assertEqual(self.s["本轮"]["当前"],2)
        self.fail(2)
        with self.assertRaises(ValueError):self.passed(2)
        with self.assertRaises(ValueError):self.begin("bad")
        self.d=self.runs/"A"
        with self.assertRaises((OSError,ValueError)):self.event("归档",实例="A",已关闭=True)
        self.close()
        with self.assertRaises(ValueError):self.begin("new",agent="agent-A")
        with self.assertRaises(ValueError):self.begin("z",extra=True)

    def test_missing_and_duplicate(self):
        self.begin("A")
        with self.assertRaises(ValueError):self.passed(2)
        with self.assertRaises(ValueError):st.submit(self.folder,dict(序=2,动作="暂停"))
        self.passed(1)
        with self.assertRaises(ValueError):self.passed(1)
        with self.assertRaises(ValueError):self.event("通过",实例="A",阶段=2,首次通过=True,证据="检查1")
        self.fail(2,action="未判")
        self.assertEqual(self.s["状态"],"待补证")
        self.close()
        self.assertEqual(self.s["连续"][:2],[1,0])

    def test_snapshot_corruption_and_rule_change(self):
        self.prefix()
        with self.assertRaises(ValueError):self.begin("extra",extra=True)
        with self.assertRaises(ValueError):self.begin("old",skill="v2",影响起点=2,变更依据="改了第二阶段")
        self.event("回退",阶段=2,依据="第二阶段规则变化")
        self.begin("new",skill="v2",影响起点=2,变更依据="改了第二阶段")
        self.fail(2)
        self.close()
        write(st.checkpoint(self.runs,self.s["冻结"][0])/"累计成果","changed")
        self.assertNotIn("交接",st.plan(self.s,self.folder))
        with self.assertRaises(ValueError):self.begin("broken",skill="v2")

    def test_old_report_and_spoofed_agent(self):
        self.begin("a")
        self.passed(1)
        self.fail(2)
        self.close()
        self.begin("b")
        write(self.d/"复制", "a evidence 1")
        with self.assertRaises(ValueError):
            self.event("通过",实例="b",阶段=1,首次通过=True,证据="复制")
        write(self.d/"调度核验.json",dict(agent="bogus"))
        with self.assertRaises(ValueError):self.passed(1)

    def train(self):
        for name in ("a","b","c"):
            self.begin(name)
            for n in range(1,st.N+1):self.passed(n)
            self.close()
        self.assertIsNone(st.plan(self.s)["交接"])
        self.assertEqual(st.plan(self.s)["起点"],1)

    def test_final_from_zero_failure(self):
        self.train()
        with self.assertRaises(ValueError):self.begin("leak",extra=True)
        self.begin("exam")
        self.passed(1)
        self.passed(2)
        self.fail(3,2)
        self.close()
        self.assertEqual(st.plan(self.s)["起点"],2)
        self.assertEqual(sum(self.s["连续"]),3)

    def test_final_qualification(self):
        self.train()
        for name in ("exam1","exam2"):
            self.begin(name)
            for n in range(1,st.N+1):self.passed(n)
            review=self.d/"教师评审.md"
            write(review,"review")
            trial=dict(id=name,agent="agent-"+name,project="模具")
            with self.assertRaises(KeyError):self.event("核分",实例=name,核验=trial,工程通过=True)
            # 独立证据的真实性另由 test_review_training 测试，此处只检查状态转移。
            with patch.object(st,"provenance",return_value=(review,"v1",False)):
                with self.assertRaises(ValueError):self.event("核分",实例=name,核验=trial,工程通过=True)
            with patch.object(st,"provenance",return_value=(review,"v1",True)):
                self.event("核分",实例=name,核验=trial,工程通过=True)
            self.close()
        self.assertEqual(self.s["状态"],"已完成")


if __name__=="__main__":
    unittest.main()
