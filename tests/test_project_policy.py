"""Static regression checks for the guide. These do not exercise a model or a Codex session."""
import json
from pathlib import Path
import re
import unittest


GUIDE = (Path(__file__).resolve().parents[1] / "guides/project.md").read_text(encoding="utf-8")
CHOICES = {
    "rules": "AGENTS.md",
    "project": "CodexDir/docs/PROJECT.md",
    "state": "CodexDir/docs/project-state.md",
    "paper": "CodexDir/docs/paper-state.md",
    "environment": "CodexDir/docs/environment.md",
    "log": "CodexDir/docs/DEVLOG.md",
    "refs": "CodexDir/references/index.md",
}


class ProjectGuideTests(unittest.TestCase):
    def test_read_only_is_not_a_questionnaire_exception(self):
        self.assertRegex(GUIDE, r"新会话首次处理[^。]*只读[^。]*初始化状态")
        self.assertRegex(GUIDE, r"只读任务[^。]*主动询问")
        self.assertNotRegex(GUIDE, r"不追问初始化|不要写文件、询问是否初始化")
        self.assertRegex(GUIDE, r"只读期间[^。]*不创建[^。]*不下载[^。]*不修改 Git")
        self.assertRegex(GUIDE, r"普通非项目问答[^。]*不询问[^。]*无人值守[^。]*不主动发起问卷")

    def test_decisions_are_per_project(self):
        self.assertIn("CodexDir/.project-context.json", GUIDE)
        self.assertRegex(GUIDE, r"配置损坏[^\n]*不当作首次使用[^\n]*不覆盖")
        self.assertRegex(GUIDE, r"`enabled`[^\n]*不重复询问")
        self.assertRegex(GUIDE, r"`declined`[^\n]*不询问[^\n]*重新配置")
        self.assertRegex(GUIDE, r"历史选择[^\n]*README.md[^\n]*AGENTS.md[^\n]*发起[^\n]*问卷")
        self.assertRegex(GUIDE, r"独立[^。]*子项目[^。]*不继承父项目")
        self.assertIn("已有同用途文档优先在原处复用", GUIDE)
        self.assertIn("只补缺失内容或更新已授权段落", GUIDE)

    def test_two_rounds_and_silent_session(self):
        self.assertRegex(GUIDE, r"交互式选择题[^\n]*对话中列出选项")
        self.assertRegex(GUIDE, r"独立完成的原任务[^\n]*未回答[^\n]*不代选[^\n]*不重复追问")
        self.assertEqual(re.findall(r"^- ([ABC])\. ([^，。]+)", GUIDE, re.M), [
            ("A", "启用项目文档管理"), ("B", "不启用"), ("C", "本次跳过")
        ])
        self.assertRegex(GUIDE, r"本次跳过[^。]*下次新会话")
        self.assertRegex(GUIDE, r"仅在用户选择启用后[^\n]*七项[^\n]*复用已有／新建／跳过[^\n]*自然语言")
        self.assertRegex(GUIDE, r"未经授权[^。]*拒绝记录也不写")

    def test_seven_document_keys_and_example_configs(self):
        rows = re.findall(r"^\| \d+ [^|`]*`(\w+)` · `([^`]+)`", GUIDE, re.M)
        self.assertEqual(rows, list(CHOICES.items()))
        declined = json.loads(re.search(r'`(\{"version".*?\})`', GUIDE)[1])
        self.assertEqual(declined, {"version": 1, "status": "declined", "documents": {}})
        enabled = json.loads(GUIDE.split("```json", 1)[1].split("```", 1)[0])
        self.assertEqual((enabled["version"], enabled["status"]), (1, "enabled"))
        self.assertEqual(enabled["documents"], {key: CHOICES[key] for key in ("state", "log")})
        self.assertTrue(enabled["parent"])
        self.assertTrue(all(link["path"] and link["purpose"] for link in enabled["related_projects"]))


class GlobalTemplateTests(unittest.TestCase):
    """Verify the distributed instructions even when the user has no guides yet."""

    @classmethod
    def setUpClass(cls):
        from scripts import toolkit
        cls.kit = toolkit
        cls.text = (toolkit.ROOT / toolkit.SOURCES[toolkit.AGENTS]).read_text(encoding="utf-8")
        cls.first_visit = cls.text.split("## 9. ", 1)[1].split("## 10. ", 1)[0]
        cls.setup = cls.text.split("### 12.2 ", 1)[1].split("### 12.3 ", 1)[0]

    def test_template_sections_and_fallback(self):
        self.assertEqual(re.findall(r"^## (\d+)\. ", self.text, re.M), list(map(str, range(1, 13))))
        self.assertIn("默认使用简体中文回答", self.text)
        self.assertIn("缺少指南", self.first_visit)
        self.assertIn("只读限制约束写入，不妨碍提问", self.first_visit)
        self.assertIn("无人值守", self.first_visit)
        self.assertIn("同一会话对同一项目不再主动询问", self.first_visit)
        self.assertIn("不套用父项目的选择", self.first_visit)
        self.assertIn("不当成首次使用", self.first_visit)
        self.assertIn("不额外创建", self.first_visit)
        self.assertEqual(re.findall(r"^- \*\*([ABC])\. ", self.first_visit, re.M), list("ABC"))
        for key, path in CHOICES.items():
            self.assertIn(f"`{key}` | `{path}`", self.first_visit)

    def test_setup_matches_distribution(self):
        kit = self.kit
        files, version = kit.distribution(kit.ROOT)
        self.assertEqual(kit.VERSION, version)
        self.assertEqual(set(files), set(kit.SOURCES))
        for rel in (*files, kit.STATE):
            self.assertIn(f"`{rel}`", self.setup)
        self.assertIn(f"`v{version}`", self.setup)
        self.assertIn("repair --preview", self.setup)
        self.assertIn("不自动安装", self.setup)
        self.assertNotIn("v1.0.1", self.setup)
