"""HAF AGY 四层 AI 治理架构离线校验测试。

验证：
1. Rules 层：各级 AGENTS.md 严格小于 AGY 单文件 24KB 上限且非空；
2. Skills 层：.agents/skills/*/SKILL.md 具备合法 YAML frontmatter（name/description）；
3. Registry & Spec 层：governance_registry.json 中所有已登记控制文档存在且包含必备章节；
4. Hooks 确定性门禁（真实子进程 stdin/stdout 联调）：
   - PreToolUse 拦截编辑废弃副本 dashboard/task-progress.js；
   - PreToolUse 拦截对缺失/缺章节 DESIGN.md 的受控模块写业务代码；
   - PreToolUse 放行编写 DESIGN.md 自身、测试文件及已有合规控制文档的受控模块；
   - PostToolUse 对合法 .py/.js 静默返回 {}，对语法损坏的 .py/.js 返回 overwriteResult 报错。
"""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
AGENTS_DIR = REPO_ROOT / ".agents"
HOOK_SCRIPT = AGENTS_DIR / "hooks" / "guard.py"


def _run_hook(payload: dict) -> dict:
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(HOOK_SCRIPT)],
        input=json.dumps(payload, ensure_ascii=False),
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(AGENTS_DIR),
        timeout=15,
    )
    assert proc.returncode == 0, f"hook 退出异常: stderr={proc.stderr}"
    return json.loads(proc.stdout)


def test_rules_files_exist_and_stay_within_agy_budget():
    rule_files = [
        REPO_ROOT / "AGENTS.md",
        REPO_ROOT / "biz_center" / "AGENTS.md",
        REPO_ROOT / "biz_center" / "dashboard" / "AGENTS.md",
        REPO_ROOT / "learning_center" / "AGENTS.md",
    ]
    total_bytes = 0
    for path in rule_files:
        assert path.is_file(), f"缺少规则文件: {path}"
        size = len(path.read_bytes())
        assert 100 < size < 24_000, f"{path} 字节数异常: {size}"
        total_bytes += size
    assert total_bytes < 20_000
    coding_std = REPO_ROOT / "CODING_STANDARDS.md"
    assert coding_std.is_file() and len(coding_std.read_bytes()) > 1000
    assert "CODING_STANDARDS.md" in (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")


def test_workspace_skills_have_valid_frontmatter():
    skills_root = AGENTS_DIR / "skills"
    skill_files = sorted(skills_root.glob("*/SKILL.md"))
    assert len(skill_files) >= 4
    skill_names = {sf.parent.name for sf in skill_files}
    assert {"spec-first", "biz-interaction", "command-center", "learning-center"}.issubset(skill_names)
    for sf in skill_files:
        text = sf.read_text(encoding="utf-8")
        assert text.startswith("---\n"), f"{sf} 缺少 YAML frontmatter"
        _, fm, body = text.split("---", 2)
        meta = yaml.safe_load(fm)
        assert isinstance(meta, dict)
        assert meta.get("name") == sf.parent.name
        assert isinstance(meta.get("description"), str) and len(meta["description"].strip()) >= 20
        assert body.strip()


def test_hooks_json_and_registry_specs_are_valid():
    hooks_cfg = json.loads((AGENTS_DIR / "hooks.json").read_text(encoding="utf-8"))
    gate = hooks_cfg["haf-governance-gate"]
    assert gate["enabled"] is True
    assert gate["PreToolUse"][0]["matcher"] == "write_file|edit_file"
    assert any(item.get("matcher") == "run_command" for item in gate["PreToolUse"])
    assert gate["PostToolUse"][0]["matcher"] == "write_file|edit_file"
    assert isinstance(gate.get("Stop"), list) and len(gate["Stop"]) >= 1
    assert gate["Stop"][0]["type"] == "command"
    assert "guard.py" in gate["Stop"][0]["command"]

    registry = json.loads((AGENTS_DIR / "governance_registry.json").read_text(encoding="utf-8"))
    assert registry["schemaVersion"] == 1
    seen_prefixes = set()
    for mod in registry["protectedModules"]:
        norm_prefix = str(mod["prefix"]).rstrip("/") + "/"
        assert norm_prefix not in seen_prefixes, f"protectedModules 存在重复前缀登记: {norm_prefix}"
        seen_prefixes.add(norm_prefix)
        spec = REPO_ROOT / mod["spec"]
        assert spec.is_file(), f"受控模块 {mod['name']} 缺少登记的控制文档 {mod['spec']}"
        content = spec.read_text(encoding="utf-8")
        for section in mod.get("requiredSections") or []:
            assert section in content, f"{mod['spec']} 缺少章节 {section!r}"
    for core_prefix in (
        "biz_center/perception/",
        "biz_center/capabilities/",
        "biz_center/campaigns/",
        "biz_center/store/",
    ):
        assert core_prefix in seen_prefixes, f"核心业务目录 {core_prefix} 未纳入 protectedModules 硬门禁"


def test_pre_tool_use_blocks_forbidden_legacy_files_and_allows_canonical():
    deny_res = _run_hook(
        {
            "hookEventName": "PreToolUse",
            "workspacePaths": [str(REPO_ROOT)],
            "cwd": str(REPO_ROOT),
            "toolCall": {
                "id": "t1",
                "name": "edit_file",
                "args": {"Path": str(REPO_ROOT / "dashboard" / "task-progress.js")},
            },
        }
    )
    assert deny_res["decision"] == "deny"
    assert "biz_center/dashboard/task-progress.js" in deny_res["reason"]

    allow_res = _run_hook(
        {
            "hookEventName": "PreToolUse",
            "workspacePaths": [str(REPO_ROOT)],
            "cwd": str(REPO_ROOT),
            "toolCall": {
                "id": "t2",
                "name": "edit_file",
                "args": {"Path": str(REPO_ROOT / "biz_center" / "dashboard" / "task-progress.js")},
            },
        }
    )
    assert allow_res["decision"] == "allow"


def test_pre_tool_use_blocks_protected_module_without_design_doc(tmp_path):
    # 在临时隔离工作区模拟受控目录 biz_center/dashboard/ 缺失 DESIGN.md 的场景
    (tmp_path / "biz_center" / "dashboard").mkdir(parents=True)
    target_js = tmp_path / "biz_center" / "dashboard" / "widget.js"

    blocked = _run_hook(
        {
            "hookEventName": "PreToolUse",
            "workspacePaths": [str(tmp_path)],
            "cwd": str(tmp_path),
            "toolCall": {"id": "t3", "name": "write_file", "args": {"Path": str(target_js)}},
        }
    )
    assert blocked["decision"] == "deny"
    assert "DESIGN.md" in blocked["reason"]

    # 放行先创建 DESIGN.md 自身
    allow_doc = _run_hook(
        {
            "hookEventName": "PreToolUse",
            "workspacePaths": [str(tmp_path)],
            "cwd": str(tmp_path),
            "toolCall": {
                "id": "t4",
                "name": "write_file",
                "args": {"Path": str(tmp_path / "biz_center" / "dashboard" / "DESIGN.md")},
            },
        }
    )
    assert allow_doc["decision"] == "allow"

    # 写一份缺关键章节的空壳 DESIGN.md -> 仍应被拦截
    (tmp_path / "biz_center" / "dashboard" / "DESIGN.md").write_text("# 空壳\n", encoding="utf-8")
    blocked_stub = _run_hook(
        {
            "hookEventName": "PreToolUse",
            "workspacePaths": [str(tmp_path)],
            "cwd": str(tmp_path),
            "toolCall": {"id": "t5", "name": "write_file", "args": {"Path": str(target_js)}},
        }
    )
    assert blocked_stub["decision"] == "deny"
    assert "缺少必要章节" in blocked_stub["reason"]

    # 补全章节后 -> 放行代码写入
    (tmp_path / "biz_center" / "dashboard" / "DESIGN.md").write_text(
        "# 控制文档\n## 非目标\n- 无\n## 验收\n- pytest\n", encoding="utf-8"
    )
    allowed = _run_hook(
        {
            "hookEventName": "PreToolUse",
            "workspacePaths": [str(tmp_path)],
            "cwd": str(tmp_path),
            "toolCall": {"id": "t6", "name": "write_file", "args": {"Path": str(target_js)}},
        }
    )
    assert allowed["decision"] == "allow"


def test_post_tool_use_checks_python_and_js_syntax(tmp_path):
    py_dir = tmp_path / "biz_center" / "api"
    js_dir = tmp_path / "biz_center" / "dashboard"
    py_dir.mkdir(parents=True)
    js_dir.mkdir(parents=True)

    good_py = py_dir / "ok.py"
    bad_py = py_dir / "broken.py"
    good_py.write_text("x = 1 + 2\n", encoding="utf-8")
    bad_py.write_text("def broken(:\n    pass\n", encoding="utf-8")

    assert (
        _run_hook(
            {
                "hookEventName": "PostToolUse",
                "workspacePaths": [str(tmp_path)],
                "cwd": str(tmp_path),
                "toolCall": {"id": "p1", "name": "write_file", "args": {"Path": str(good_py)}},
            }
        )
        == {}
    )
    bad_py_res = _run_hook(
        {
            "hookEventName": "PostToolUse",
            "workspacePaths": [str(tmp_path)],
            "cwd": str(tmp_path),
            "toolCall": {"id": "p2", "name": "write_file", "args": {"Path": str(bad_py)}},
        }
    )
    assert "Python 语法校验失败" in bad_py_res.get("overwriteResult", "")

    if shutil.which("node"):
        good_js = js_dir / "ok.js"
        bad_js = js_dir / "broken.js"
        good_js.write_text("const a = 1;\n", encoding="utf-8")
        bad_js.write_text("const a = ;\n", encoding="utf-8")
        assert (
            _run_hook(
                {
                    "hookEventName": "PostToolUse",
                    "workspacePaths": [str(tmp_path)],
                    "cwd": str(tmp_path),
                    "toolCall": {"id": "j1", "name": "write_file", "args": {"Path": str(good_js)}},
                }
            )
            == {}
        )
        bad_js_res = _run_hook(
            {
                "hookEventName": "PostToolUse",
                "workspacePaths": [str(tmp_path)],
                "cwd": str(tmp_path),
                "toolCall": {"id": "j2", "name": "write_file", "args": {"Path": str(bad_js)}},
            }
        )
        assert "JS 语法校验失败" in bad_js_res.get("overwriteResult", "")


def test_learning_center_is_governed_by_agy_pre_and_post_hooks(tmp_path):
    lc_dir = tmp_path / "learning_center" / "recorder"
    lc_dir.mkdir(parents=True)
    target_py = lc_dir / "sample.py"

    # 1) Missing DESIGN.md -> denied by PreToolUse
    blocked = _run_hook(
        {
            "hookEventName": "PreToolUse",
            "workspacePaths": [str(tmp_path)],
            "cwd": str(tmp_path),
            "toolCall": {"id": "lc1", "name": "write_file", "args": {"Path": str(target_py)}},
        }
    )
    assert blocked["decision"] == "deny"
    assert "learning_center/DESIGN.md" in blocked["reason"]

    # 2) Valid DESIGN.md with required sections -> allowed
    (tmp_path / "learning_center" / "DESIGN.md").write_text(
        "# 设计\n## 非目标\n- 无\n## 输出标准\n- v1\n## 验收\n- pytest\n",
        encoding="utf-8",
    )
    allowed = _run_hook(
        {
            "hookEventName": "PreToolUse",
            "workspacePaths": [str(tmp_path)],
            "cwd": str(tmp_path),
            "toolCall": {"id": "lc2", "name": "write_file", "args": {"Path": str(target_py)}},
        }
    )
    assert allowed["decision"] == "allow"

    # 3) Broken Python syntax inside learning_center/ -> caught by PostToolUse
    target_py.write_text("def oops(:\n    pass\n", encoding="utf-8")
    post_res = _run_hook(
        {
            "hookEventName": "PostToolUse",
            "workspacePaths": [str(tmp_path)],
            "cwd": str(tmp_path),
            "toolCall": {"id": "lc3", "name": "write_file", "args": {"Path": str(target_py)}},
        }
    )
    assert "Python 语法校验失败" in post_res.get("overwriteResult", "")


def test_pre_tool_use_blocks_forbidden_write_prefixes():
    for rel in (
        "data/debug.png",
        "scratch/tmp.png",
        "work/out.html",
        "runs/stray.png",
        "biz_center/runs/dialog_snapshots/receipt.png",
        "biz_center/runs/tracker_snapshots/item.png",
        "map_parser/biz_center/data/twins.db",
        "tools/biz_center/data/twins.db",
    ):
        res = _run_hook(
            {
                "hookEventName": "PreToolUse",
                "workspacePaths": [str(REPO_ROOT)],
                "cwd": str(REPO_ROOT),
                "toolCall": {
                    "id": f"fw-{rel}",
                    "name": "write_file",
                    "args": {"Path": str(REPO_ROOT / rel)},
                },
            }
        )
        assert res["decision"] == "deny", f"应拦截禁止散落目录写入: {rel}"


def test_workspace_rules_have_valid_agy_frontmatter():
    rules_dir = AGENTS_DIR / "rules"
    expected_rules = {
        "python-standards.md": "glob",
        "frontend-standards.md": "glob",
        "config-yaml-standards.md": "glob",
        "spec-first-planning.md": "model_decision",
        "campaign-shimen.md": "glob",
    }
    valid_triggers = {"always_on", "glob", "model_decision", "manual"}
    for filename, expected_trigger in expected_rules.items():
        path = rules_dir / filename
        assert path.is_file(), f"缺少官方模块化规则文件: {path}"
        raw_bytes = path.read_bytes()
        assert 200 < len(raw_bytes) < 24_000, f"{filename} 大小超出 AGY 预算: {len(raw_bytes)}"
        text = raw_bytes.decode("utf-8")
        assert text.startswith("---\n"), f"{filename} 缺少 YAML frontmatter"
        _, fm, body = text.split("---", 2)
        meta = yaml.safe_load(fm)
        assert isinstance(meta, dict)
        # 严格检查官方小写蛇形键名，防止误用 camelCase 被 AGY 静默忽略
        for key in meta:
            assert key == key.lower(), f"{filename} frontmatter 禁止使用大写/camelCase 键: {key!r}"
        trigger = meta.get("trigger")
        assert trigger in valid_triggers and trigger == expected_trigger
        assert isinstance(meta.get("description"), str) and len(meta["description"].strip()) >= 10
        if trigger == "glob":
            assert isinstance(meta.get("globs"), str) and meta["globs"].strip()
            for part in [p.strip() for p in meta["globs"].split(",") if p.strip()]:
                assert part.startswith("**/"), (
                    f"{filename} 的 glob {part!r} 必须以 **/ 开头以匹配 AGY 绝对路径规则"
                )
        assert body.strip()


def test_workspace_workflows_exist():
    skills_dir = AGENTS_DIR / "skills"
    workflows_dir = AGENTS_DIR / "workflows"
    for name in ("plan-and-execute", "code-standards-audit"):
        skill_path = skills_dir / name / "SKILL.md"
        assert skill_path.is_file(), f"缺少迁移后的官方工作流技能文件: {skill_path}"
        text = skill_path.read_text(encoding="utf-8")
        assert text.startswith("---\n"), f"{skill_path} 缺少 YAML frontmatter"
        _, fm, body = text.split("---", 2)
        meta = yaml.safe_load(fm)
        assert isinstance(meta, dict) and meta.get("name") == name
        assert isinstance(meta.get("description"), str) and meta["description"].strip()
        assert "## Step 1" in body
        assert not (workflows_dir / f"{name}.md").exists(), (
            f"已废弃旧 workflow {name}.md 应归档为 .md.bak，避免与 Skill 重复"
        )


def test_post_tool_use_enforces_ast_code_standards(tmp_path):
    api_dir = tmp_path / "biz_center" / "api"
    api_dir.mkdir(parents=True)

    def _run_post(py_file: Path) -> dict:
        return _run_hook(
            {
                "hookEventName": "PostToolUse",
                "workspacePaths": [str(tmp_path)],
                "cwd": str(tmp_path),
                "toolCall": {"id": f"ast-{py_file.name}", "name": "write_file", "args": {"Path": str(py_file)}},
            }
        )

    # 1) 合规文件 -> 静默放行 {}
    clean_py = api_dir / "clean_helper.py"
    clean_py.write_text(
        "from __future__ import annotations\n\n"
        "_MAX_RETRY_COUNT = 3\n\n"
        "class CleanService:\n"
        "    pass\n\n"
        "def get_status_text(timeout_sec: float = 1.0) -> str:\n"
        "    return str(timeout_sec)\n",
        encoding="utf-8",
    )
    assert _run_post(clean_py) == {}

    # 2) 裸 except: -> 实时拦截
    bare_except_py = api_dir / "bare_except.py"
    bare_except_py.write_text("def run_job():\n    try:\n        return 1\n    except:\n        return 0\n", encoding="utf-8")
    res = _run_post(bare_except_py)
    assert "代码规范实时拦截" in res.get("overwriteResult", "")
    assert "裸 except" in res["overwriteResult"]

    # 3) 重复声明 constants.py 公共常量 -> 实时拦截
    dup_const_py = api_dir / "dup_const.py"
    dup_const_py.write_text("STALL_ALLOWED_SCENES = frozenset({'长安城'})\n", encoding="utf-8")
    res = _run_post(dup_const_py)
    assert "重复声明跨模块公共常量" in res.get("overwriteResult", "")

    # 4) 非规范类名/函数名 -> 实时拦截
    bad_name_py = api_dir / "bad_names.py"
    bad_name_py.write_text("class bad_cls:\n    pass\n\ndef BadFunc():\n    return 1\n", encoding="utf-8")
    res = _run_post(bad_name_py)
    assert "PascalCase" in res.get("overwriteResult", "")
    assert "snake_case" in res.get("overwriteResult", "")

    # 5) 新增 cv2.imread 与硬编码模板路径 -> 实时拦截
    bad_io_py = api_dir / "bad_io.py"
    bad_io_py.write_text(
        "import cv2\n"
        "def load_tpl():\n"
        "    return cv2.imread('biz_center/config/ui/btn.png')\n",
        encoding="utf-8",
    )
    res = _run_post(bad_io_py)
    assert "cv2.imread()" in res.get("overwriteResult", "")
    assert "硬编码视觉模板路径" in res.get("overwriteResult", "")

    # 6) constants.py 导出可变列表 / 小写名 / 超数量上限 -> 实时拦截
    const_py = tmp_path / "biz_center" / "constants.py"
    lines = ["BAD_LIST = [1, 2, 3]", "lower_const = 1"] + [f"CONST_{idx} = {idx}" for idx in range(40)]
    const_py.write_text("\n".join(lines) + "\n", encoding="utf-8")
    res = _run_post(const_py)
    assert "可变容器" in res.get("overwriteResult", "")
    assert "UPPER_SNAKE_CASE" in res.get("overwriteResult", "")
    assert "公开常量数超限" in res.get("overwriteResult", "")

    # 7) perception 反向导入 capabilities/campaigns -> 实时拦截
    perc_dir = tmp_path / "biz_center" / "perception"
    perc_dir.mkdir(parents=True)
    bad_perc_py = perc_dir / "bad_layer.py"
    bad_perc_py.write_text("from biz_center.capabilities.scene_interact import TargetInteractor\n", encoding="utf-8")
    res = _run_post(bad_perc_py)
    assert "禁止反向导入" in res.get("overwriteResult", "")

    # 8) capabilities / campaigns 热路径 time.sleep(>=1.0) -> 实时拦截
    cap_dir = tmp_path / "biz_center" / "capabilities"
    cap_dir.mkdir(parents=True)
    bad_sleep_py = cap_dir / "bad_sleep.py"
    bad_sleep_py.write_text("import time\ndef click_btn():\n    time.sleep(1.2)\n", encoding="utf-8")
    res = _run_post(bad_sleep_py)
    assert "长盲等" in res.get("overwriteResult", "")


def test_stop_hook_blocks_violations_and_avoids_loop(tmp_path):
    git_bin = shutil.which("git")
    if not git_bin:
        pytest.skip("环境未安装 git，跳过 Stop 钩子 git 工作区检测测试")

    subprocess.run([git_bin, "init", "-q"], cwd=str(tmp_path), check=True)
    bad_dir = tmp_path / "biz_center" / "api"
    bad_dir.mkdir(parents=True)
    bad_file = bad_dir / "violating.py"
    bad_file.write_text(
        "def BadHandler():\n    try:\n        return 1\n    except:\n        return 0\n",
        encoding="utf-8",
    )

    # 1) 正常结束且未续跑 -> 拦截并要求继续修复
    blocked = _run_hook(
        {
            "hookEventName": "Stop",
            "workspacePaths": [str(tmp_path)],
            "cwd": str(tmp_path),
            "terminationReason": "NO_TOOL_CALL",
            "continuationActive": False,
        }
    )
    assert blocked.get("decision") == "continue"
    assert "收尾门禁" in blocked.get("reason", "")
    assert "violating.py" in blocked.get("reason", "")

    # 2) continuationActive=True -> 强制放行，严防死循环
    no_loop = _run_hook(
        {
            "hookEventName": "Stop",
            "workspacePaths": [str(tmp_path)],
            "cwd": str(tmp_path),
            "terminationReason": "NO_TOOL_CALL",
            "continuationActive": True,
        }
    )
    assert no_loop == {}

    # 3) 修复违规后 -> 静默放行 {}
    bad_file.write_text("def handle_request() -> int:\n    return 1\n", encoding="utf-8")
    clean = _run_hook(
        {
            "hookEventName": "Stop",
            "workspacePaths": [str(tmp_path)],
            "cwd": str(tmp_path),
            "terminationReason": "NO_TOOL_CALL",
            "continuationActive": False,
        }
    )
    assert clean == {}


def test_stop_hook_detects_violations_in_nested_biz_center_repo(tmp_path):
    """兼容 HAF 顶层仓 + biz_center 独立子仓（根目录忽略 biz_center/）场景。"""
    git_bin = shutil.which("git")
    if not git_bin:
        pytest.skip("环境未安装 git，跳过 Stop 钩子多仓检测测试")

    subprocess.run([git_bin, "init", "-q"], cwd=str(tmp_path), check=True)
    (tmp_path / ".gitignore").write_text("/biz_center/\n", encoding="utf-8")
    biz_root = tmp_path / "biz_center"
    (biz_root / "api").mkdir(parents=True)
    subprocess.run([git_bin, "init", "-q"], cwd=str(biz_root), check=True)

    bad_file = biz_root / "api" / "nested_bad.py"
    bad_file.write_text("def BadNested():\n    return 1\n", encoding="utf-8")

    blocked = _run_hook(
        {
            "hookEventName": "Stop",
            "workspacePaths": [str(tmp_path)],
            "cwd": str(tmp_path),
            "terminationReason": "NO_TOOL_CALL",
            "continuationActive": False,
        }
    )
    assert blocked.get("decision") == "continue"
    assert "biz_center/api/nested_bad.py" in blocked.get("reason", "")


def test_stop_hook_isolates_checks_by_conversation_id(tmp_path):
    """多代理并行会话隔离：会话 A 写入违规代码时，只读/无关会话 B 绝不被 Stop 钩子连坐打回。"""
    api_dir = tmp_path / "biz_center" / "api"
    dash_dir = tmp_path / "biz_center" / "dashboard"
    api_dir.mkdir(parents=True)
    dash_dir.mkdir(parents=True)

    conv_a = "conv-alpha-isolation-001"
    conv_b = "conv-beta-isolation-002"
    conv_readonly = "conv-readonly-isolation-003"

    bad_a = api_dir / "violating_a.py"
    bad_a.write_text("def BadSessionA():\n    try:\n        return 1\n    except:\n        return 0\n", encoding="utf-8")
    ok_js_b = dash_dir / "panel_b.js"
    ok_js_b.write_text("const ok = true;\n", encoding="utf-8")

    # 1) 会话 A 写入违规 .py -> PostToolUse 记账并实时报警
    post_a = _run_hook(
        {
            "hookEventName": "PostToolUse",
            "conversationId": conv_a,
            "workspacePaths": [str(tmp_path)],
            "cwd": str(tmp_path),
            "toolCall": {"id": "pa1", "name": "write_file", "args": {"Path": str(bad_a)}},
        }
    )
    assert "代码规范实时拦截" in post_a.get("overwriteResult", "")

    # 2) 会话 B 仅写了合法 JS -> PostToolUse 记账并放行
    assert (
        _run_hook(
            {
                "hookEventName": "PostToolUse",
                "conversationId": conv_b,
                "workspacePaths": [str(tmp_path)],
                "cwd": str(tmp_path),
                "toolCall": {"id": "pb1", "name": "write_file", "args": {"Path": str(ok_js_b)}},
            }
        )
        == {}
    )

    # 3) 只读会话与会话 B 触发 Stop -> 均必须直接放行 {}，不受会话 A 违规文件影响
    for clean_conv in (conv_readonly, conv_b):
        res = _run_hook(
            {
                "hookEventName": "Stop",
                "conversationId": clean_conv,
                "workspacePaths": [str(tmp_path)],
                "cwd": str(tmp_path),
                "terminationReason": "NO_TOOL_CALL",
                "continuationActive": False,
            }
        )
        assert res == {}, f"无关/只读会话 {clean_conv} 不应被其他会话的违规文件拦截"

    # 4) 会话 A 自身触发 Stop -> 精准拦截 violating_a.py
    stop_a = _run_hook(
        {
            "hookEventName": "Stop",
            "conversationId": conv_a,
            "workspacePaths": [str(tmp_path)],
            "cwd": str(tmp_path),
            "terminationReason": "NO_TOOL_CALL",
            "continuationActive": False,
        }
    )
    assert stop_a.get("decision") == "continue"
    assert "biz_center/api/violating_a.py" in stop_a.get("reason", "")

    # 5) 会话 A 修复违规后触发 Stop -> 静默放行 {}
    bad_a.write_text("def handle_session_a() -> int:\n    return 1\n", encoding="utf-8")
    stop_a_fixed = _run_hook(
        {
            "hookEventName": "Stop",
            "conversationId": conv_a,
            "workspacePaths": [str(tmp_path)],
            "cwd": str(tmp_path),
            "terminationReason": "NO_TOOL_CALL",
            "continuationActive": False,
        }
    )
    assert stop_a_fixed == {}


def test_pre_tool_use_blocks_destructive_git_commands():
    blocked_cmds = (
        "git reset --hard",
        "git -C biz_center reset --hard HEAD~1",
        "git checkout -- .",
        "git checkout .",
        "git restore --worktree .",
        "git clean -fd",
        "git clean -fdx",
        "git clean --force -d",
    )
    for cmd in blocked_cmds:
        res = _run_hook(
            {
                "hookEventName": "PreToolUse",
                "workspacePaths": [str(REPO_ROOT)],
                "cwd": str(REPO_ROOT),
                "toolCall": {"id": "cmd-deny", "name": "run_command", "args": {"CommandLine": cmd}},
            }
        )
        assert res.get("decision") == "deny", f"应拦截破坏性命令: {cmd}"
        assert "防撞车拦截" in res.get("reason", "")

    allowed_cmds = (
        "git status --short",
        "git diff --stat",
        "git checkout -b feat/test",
        "git checkout -- biz_center/api/ok.py",
        "git clean -nd",
        "python -X utf8 -m pytest -q tests/test_agy_governance.py",
    )
    for cmd in allowed_cmds:
        res = _run_hook(
            {
                "hookEventName": "PreToolUse",
                "workspacePaths": [str(REPO_ROOT)],
                "cwd": str(REPO_ROOT),
                "toolCall": {"id": "cmd-allow", "name": "run_command", "args": {"CommandLine": cmd}},
            }
        )
        assert res.get("decision") == "allow", f"正常命令不应被误拦: {cmd}"


def test_subagent_orchestration_and_static_agents_valid():
    skill_path = AGENTS_DIR / "skills" / "subagent-orchestration" / "SKILL.md"
    assert skill_path.is_file()
    skill_text = skill_path.read_text(encoding="utf-8")
    _, skill_fm, skill_body = skill_text.split("---", 2)
    skill_meta = yaml.safe_load(skill_fm)
    assert skill_meta.get("name") == "subagent-orchestration"
    assert "biz-framework-dev" in skill_body and "campaign-dev" in skill_body

    expected_agents = {
        "biz-framework-dev": True,
        "campaign-dev": False,
        "shimen-dev": False,
        "biz-ops-dev": True,
        "aux-dev": False,
    }
    agents_dir = AGENTS_DIR / "agents"
    for agent_name, expected_main in expected_agents.items():
        path = agents_dir / f"{agent_name}.md"
        assert path.is_file(), f"缺少静态子代理定义: {path}"
        text = path.read_text(encoding="utf-8")
        assert text.startswith("---\n"), f"{path} 缺少 YAML frontmatter"
        _, fm, body = text.split("---", 2)
        meta = yaml.safe_load(fm)
        assert isinstance(meta, dict)
        assert meta.get("name") == agent_name
        assert isinstance(meta.get("description"), str) and len(meta["description"].strip()) >= 20
        assert meta.get("subagent") is True
        assert meta.get("mainAgent") is expected_main
        assert isinstance(meta.get("tools"), list) and len(meta["tools"]) >= 3
        assert "manage_task" in meta["tools"], f"{agent_name} 应包含 manage_task 工具以支持后台命令跟进"
        assert body.strip()

    py_rule = (AGENTS_DIR / "rules" / "python-standards.md").read_text(encoding="utf-8")
    fe_rule = (AGENTS_DIR / "rules" / "frontend-standards.md").read_text(encoding="utf-8")
    assert "biz_center.image_io.read_image_bgr" in py_rule
    assert "html(...)" in fe_rule


def test_shimen_campaign_rule_agent_and_templates_valid():
    shimen_rule = (AGENTS_DIR / "rules" / "campaign-shimen.md").read_text(encoding="utf-8")
    assert "shimen*.py" in shimen_rule
    assert "begin_effect" in shimen_rule and "return_to_purchase" in shimen_rule
    assert "test_shimen_batch.py" in shimen_rule

    shimen_agent = (AGENTS_DIR / "agents" / "shimen-dev.md").read_text(encoding="utf-8")
    assert "biz_center/campaigns/shimen.py" in shimen_agent
    assert "biz_center/campaigns/shimen_assistance.py" in shimen_agent
    assert "biz_center/run_shimen.py" in shimen_agent
    assert "solo" in shimen_agent and "biz-framework-dev" in shimen_agent

    tpl_root = AGENTS_DIR / "skills" / "subagent-orchestration" / "resources"
    rule_tpl = (tpl_root / "CAMPAIGN_RULE_TEMPLATE.md").read_text(encoding="utf-8")
    agent_tpl = (tpl_root / "CAMPAIGN_AGENT_TEMPLATE.md").read_text(encoding="utf-8")
    assert "**/biz_center/campaigns/<campaign_slug>*.py" in rule_tpl
    assert "manage_task" in agent_tpl
    for tpl in (rule_tpl, agent_tpl):
        assert "<campaign_slug>" in tpl
        assert "solo" in tpl and "party" in tpl
    assert "回报格式" in agent_tpl
