"""Offline discovery of board trace measurements and local edits."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
from skill_router import find_tools


class TraceRouter(unittest.TestCase):
    def check_first(self, command, *queries):
        for query in queries:
            with self.subTest(query=query):
                self.assertEqual([hit["subcommand"] for hit in find_tools(query, 1)], [command])

    def test_local_edits(self):
        self.check_first("trace-trial",
                         "帮我把 U1 的 3 脚和 R2 的 1 脚这对焊盘之间的走线缩短一点",
                         "把 RESET 这条线拉直一点，原来的分支要保留",
                         "保留支路，把复位信号线改短些",
                         "把 U1.8 到 C3.1 这段拉直", "缩短走线", "shorten trace")

    def test_measurements(self):
        self.check_first("trace-trial",
                         "量一下从 MCU 到连接器的端到端路径有多长",
                         "这条信号经过串联电阻，帮我算一下 xNet 的总长度",
                         "算一下 U1 的 3 脚到 R2 的 1 脚有多长",
                         "经过串阻的信号线一共多长", "测一下 U1.3/R3.1/R3.2/J1.3 的总长度",
                         "查一下这两个焊盘之间的实际线长", "这段走线换层几次", "trace length")

    def test_detours(self):
        self.check_first("trace-trial",
                         "帮我自动找出板上绕远的走线", "自动查找绕远走线",
                         "全板扫一遍，哪些信号线绕了远路", "AI 布线后找出可以缩短的走线",
                         "自动筛查 PCB 上最绕的走线", "全板找出所有绕远的网络",
                         "看看 PCB 上哪几条线绕路了", "走线太绕了，能改短吗")

    def test_layout_candidates(self):
        self.check_first("layout-compare",
                         "对比多版 AI 布线的路径长度和换层次数",
                         "比较两版 AI 布线，哪一版走线绕远了",
                         "这几版 AI 布线哪版的去耦走线最短", "比较两版自动布线的走线长度")

    def test_unrelated_queries(self):
        self.check_first("rst-calc", "帮我设计 RESET 复位电路", "复位电路的脉冲要多长")
        for query in ("保留固件分支，缩短编译时间", "git reset 之后原来的分支要保留",
                      "量一下复位线的电压", "测量串联电阻的阻值", "缩短 MCU 固件分支的端到端测试时间",
                      "端到端测试需要多长时间", "从浏览器到服务器的端到端路径长度",
                      "缩短固件分支上的文件路径长度", "计算连接器的外壳长度"):
            with self.subTest(query=query):
                self.assertNotIn("trace-trial", [hit["subcommand"] for hit in find_tools(query, 1)])


if __name__ == "__main__":
    unittest.main()
