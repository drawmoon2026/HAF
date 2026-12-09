"""HAF AGY Lifecycle Hook 确定性硬门禁。

支持事件（遵循 Antigravity hooks.json camelCase JSON 契约）：
- PreToolUse (write_file | edit_file | run_command):
    1. 拦截对废弃旧副本（如 dashboard/task-progress.js）的误改；
    2. 拦截对禁止散落写入目录前缀的写入；
    3. 拦截对已登记受控模块在缺少有效 DESIGN.md / ARCHITECTURE.md 时的代码写入；
    4. 拦截 run_command 中的破坏性 Git 清盘命令（防多代理并行误清未提交改动）。
- PostToolUse (write_file | edit_file):
    1. 按 conversationId 在系统临时目录记录本会话触达的文件路径（供 Stop 会话隔离校验，零仓库污染）；
    2. 修改 .py 文件后即刻执行 py_compile 语法检查 + 零依赖 AST 代码规范检查（biz_center/ 生产代码）；
    3. 修改 biz_center/dashboard/*.js 后即刻执行 node --check 语法检查；
    4. 修改 biz_center/config/*.yaml 后即刻执行离线资源校验（test_offline_resources.py）。
- Stop:
    1. 在正常结束且 continuationActive 非真时，若含 conversationId 则仅校验本会话改过的 biz_center/ 生产 .py 文件（只读/无关子代理直接放行）；无 conversationId 时兼容回退 git status 全仓扫描；
    2. 若存在代码规范违规，返回 decision="continue" 拦截交差并驱动修复；确保单轮最多打回一次防死循环。
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any, Dict, Final, Optional

AGENTS_DIR: Final[Path] = Path(__file__).resolve().parents[1]
DEFAULT_REGISTRY_PATH: Final[Path] = AGENTS_DIR / "governance_registry.json"
_DEFAULT_HAF_VENV_PYTHON: Final[Path] = Path(r"D:\pyenv\venvs\haf\Scripts\python.exe")
_PY_COMPILE_PREFIXES: Final[tuple[str, ...]] = (
    "biz_center/",
    "learning_center/",
    "capture_center/",
    "rdp_center/",
    "map_parser/",
    "master/",
    ".agents/hooks/",
)

_UPPER_SNAKE_RE: Final[re.Pattern[str]] = re.compile(r"^[A-Z][A-Z0-9_]*$")
_SNAKE_CASE_RE: Final[re.Pattern[str]] = re.compile(r"^_?[a-z][a-z0-9_]*$")
_PASCAL_CASE_RE: Final[re.Pattern[str]] = re.compile(r"^_?[A-Z][A-Za-z0-9]*$")
_SINGLE_SOURCE_CONSTANTS: Final[frozenset[str]] = frozenset({
    "STALL_ALLOWED_SCENES",
    "BASE_RESOLUTION_WH",
    "VALID_INTERACT_INTENTS",
    "HOTKEY_GIVE",
    "HOTKEY_ATTACK",
})
_TEMPLATE_PATH_EXEMPT: Final[frozenset[str]] = frozenset({
    "biz_center/perception/template_registry.py",
})
_MUTABLE_CALL_NAMES: Final[frozenset[str]] = frozenset({"list", "dict", "set"})
_MAX_GLOBAL_CONSTANTS_COUNT: Final[int] = 40
_MAX_STOP_VIOLATIONS_SHOWN: Final[int] = 12
_TOUCHED_STATE_ROOT: Final[Path] = Path(tempfile.gettempdir()) / "haf_agy_touched"
_TOUCHED_MAX_ENTRIES: Final[int] = 200
_TOUCHED_TTL_SEC: Final[float] = 24.0 * 3600.0
_GIT_ARG: Final[str] = r'(?:"[^"]+"|\'[^\']+\'|\S+)'
_GIT_CMD_PREFIX: Final[str] = (
    r"(?:^|[\s;|&(])git(?:\.exe)?"
    rf"(?:\s+(?:-[Cc]\s+{_GIT_ARG}|--(?:git-dir|work-tree|namespace)\s+{_GIT_ARG}|-\S+))*\s+"
)
_DESTRUCTIVE_GIT_PATTERNS: Final[tuple[tuple[str, re.Pattern[str]], ...]] = (
    (
        "git reset --hard",
        re.compile(rf"{_GIT_CMD_PREFIX}reset\b[^\n;|&]*--hard\b", re.IGNORECASE),
    ),
    (
        "git checkout .",
        re.compile(rf"{_GIT_CMD_PREFIX}checkout\s+(?:--\s+)?\.(?:\s|$|[;|&)])", re.IGNORECASE),
    ),
    (
        "git restore .",
        re.compile(
            rf"{_GIT_CMD_PREFIX}restore\s+(?:(?:--staged|--worktree|-W|-S)\s+)*(?:--\s+)?\.(?:\s|$|[;|&)])",
            re.IGNORECASE,
        ),
    ),
    (
        "git clean -f",
        re.compile(
            rf"{_GIT_CMD_PREFIX}clean\b(?=[^\n;|&]*(?:\s-[a-zA-Z]*f|--force\b))",
            re.IGNORECASE,
        ),
    ),
)


def _load_registry(path: Path = DEFAULT_REGISTRY_PATH) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _resolve_pytest_python() -> str:
    env_py = (os.environ.get("HAF_PYTHON") or "").strip()
    if env_py and Path(env_py).is_file():
        return str(Path(env_py))
    if _DEFAULT_HAF_VENV_PYTHON.is_file():
        return str(_DEFAULT_HAF_VENV_PYTHON)
    return sys.executable


def _resolve_workspace_root(payload: Dict[str, Any]) -> Path:
    ws = payload.get("workspacePaths")
    if isinstance(ws, list) and ws:
        return Path(str(ws[0])).resolve()
    cwd = payload.get("cwd")
    if cwd:
        return Path(str(cwd)).resolve()
    return AGENTS_DIR.parent.resolve()


def _extract_target_path(payload: Dict[str, Any], root: Path) -> Optional[Path]:
    tool_call = payload.get("toolCall") or {}
    args = tool_call.get("args") or {}
    raw = args.get("Path") or args.get("path") or args.get("TargetFile")
    if not raw or not isinstance(raw, str):
        return None
    p = Path(raw)
    return p.resolve() if p.is_absolute() else (root / p).resolve()


def _rel_posix(target: Path, root: Path) -> Optional[str]:
    try:
        return target.relative_to(root).as_posix()
    except ValueError:
        return None


def _is_test_path(rel: str) -> bool:
    parts = [p.lower() for p in rel.split("/")]
    return "tests" in parts or parts[-1].startswith("test_")


def _extract_conversation_id(payload: Dict[str, Any]) -> str:
    raw = payload.get("conversationId")
    return raw.strip() if isinstance(raw, str) else ""


def _session_state_path(root: Path, conversation_id: str) -> Path:
    ws_hash = hashlib.sha256(str(root.resolve()).lower().encode("utf-8")).hexdigest()[:16]
    safe_conv = re.sub(r"[^A-Za-z0-9_.-]+", "_", conversation_id)[:80] or "default"
    return _TOUCHED_STATE_ROOT / ws_hash / f"{safe_conv}.json"


def _prune_expired_session_files(state_dir: Path, now_ts: float) -> None:
    try:
        for item in state_dir.iterdir():
            if item.suffix != ".json":
                continue
            try:
                if now_ts - item.stat().st_mtime > _TOUCHED_TTL_SEC:
                    item.unlink(missing_ok=True)
            except OSError:
                continue
    except OSError:
        return


def _record_session_touched_file(root: Path, conversation_id: str, rel: str) -> None:
    if not conversation_id or not rel:
        return
    state_file = _session_state_path(root, conversation_id)
    now_ts = time.time()
    try:
        state_file.parent.mkdir(parents=True, exist_ok=True)
        _prune_expired_session_files(state_file.parent, now_ts)
        files: list[str] = []
        if state_file.is_file():
            try:
                loaded = json.loads(state_file.read_text(encoding="utf-8"))
                if isinstance(loaded, dict) and isinstance(loaded.get("files"), list):
                    files = [str(p) for p in loaded["files"] if isinstance(p, str)]
            except (OSError, ValueError):
                files = []
        if rel in files:
            files.remove(rel)
        files.append(rel)
        if len(files) > _TOUCHED_MAX_ENTRIES:
            files = files[-_TOUCHED_MAX_ENTRIES:]
        tmp_file = state_file.with_suffix(f".{os.getpid()}.tmp")
        tmp_file.write_text(
            json.dumps({"updatedAt": now_ts, "files": files}, ensure_ascii=False),
            encoding="utf-8",
        )
        os.replace(tmp_file, state_file)
    except OSError:
        return


def _load_session_touched_files(root: Path, conversation_id: str) -> list[str]:
    if not conversation_id:
        return []
    state_file = _session_state_path(root, conversation_id)
    if not state_file.is_file():
        return []
    try:
        loaded = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(loaded, dict) or not isinstance(loaded.get("files"), list):
        return []
    return [str(p) for p in loaded["files"] if isinstance(p, str)]


def _check_destructive_run_command(payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    tool_call = payload.get("toolCall") or {}
    args = tool_call.get("args") or {}
    tool_name = str(tool_call.get("name") or "")
    raw_cmd = args.get("CommandLine") or args.get("command")
    if tool_name != "run_command" and not raw_cmd:
        return None
    if not isinstance(raw_cmd, str) or not raw_cmd.strip():
        return None
    for label, pattern in _DESTRUCTIVE_GIT_PATTERNS:
        if pattern.search(raw_cmd):
            return {
                "decision": "deny",
                "reason": (
                    f"[AGY 防撞车拦截] 禁止在代理会话中执行破坏性 Git 清盘命令（命中 `{label}`），"
                    "避免清空主窗口或其他子代理未提交改动。如确需操作请由用户在终端手动执行。"
                ),
            }
    return None


def handle_pre_tool_use(payload: Dict[str, Any], registry: Dict[str, Any]) -> Dict[str, Any]:
    cmd_block = _check_destructive_run_command(payload)
    if cmd_block is not None:
        return cmd_block

    root = _resolve_workspace_root(payload)
    target = _extract_target_path(payload, root)
    if target is None:
        return {"decision": "allow"}
    rel = _rel_posix(target, root)
    if rel is None:
        return {"decision": "allow"}
    rel_lower = rel.lower()

    # 1. 硬拦截废弃旧副本
    for item in registry.get("forbiddenLegacyFiles") or []:
        if rel_lower == str(item["path"]).lower():
            replacement = item.get("replacement", "")
            return {
                "decision": "deny",
                "reason": (
                    f"[AGY 治理拦截] 禁止编辑已废弃副本 `{rel}`。"
                    f"请改为编辑唯一真相源 `{replacement}`。"
                ),
            }

    # 1b. 硬拦截禁止散落写入目录前缀与子目录误建嵌套 biz_center/data/
    if "/biz_center/data/" in rel_lower:
        return {
            "decision": "deny",
            "reason": (
                f"[AGY 治理拦截] 禁止在子目录内误建嵌套业务状态库目录（目标：`{rel}`）。"
                "唯一业务状态库路径为根目录 `biz_center/data/twins.db`。"
            ),
        }
    for item in registry.get("forbiddenWritePrefixes") or []:
        prefix = str(item["prefix"]).rstrip("/") + "/"
        if rel_lower.startswith(prefix.lower()):
            why = item.get("reason") or f"禁止向受限目录 `{prefix}` 写入文件。"
            return {
                "decision": "deny",
                "reason": f"[AGY 治理拦截] {why}（目标：`{rel}`）",
            }

    # 2. 放行文档与测试文件
    exempt = {name.lower() for name in (registry.get("exemptFilenames") or [])}
    if target.name.lower() in exempt or _is_test_path(rel):
        return {"decision": "allow"}

    # 3. 检查受控模块是否具备有效的初始化控制文档
    for mod in registry.get("protectedModules") or []:
        prefix = str(mod["prefix"]).rstrip("/") + "/"
        if rel_lower.startswith(prefix.lower()):
            spec_rel = str(mod["spec"])
            spec_path = (root / spec_rel).resolve()
            if not spec_path.is_file():
                return {
                    "decision": "deny",
                    "reason": (
                        f"[AGY 治理拦截] 模块「{mod['name']}」缺少初始化控制文档 `{spec_rel}`。"
                        "请先按 `.agents/skills/spec-first/SKILL.md` 生成控制文档并获人工确认，再修改实现代码。"
                    ),
                }
            text = spec_path.read_text(encoding="utf-8", errors="ignore")
            missing = [sec for sec in (mod.get("requiredSections") or []) if sec not in text]
            if missing:
                return {
                    "decision": "deny",
                    "reason": (
                        f"[AGY 治理拦截] 控制文档 `{spec_rel}` 缺少必要章节 {missing}。"
                        "请先补全边界与验收定义，再修改实现代码。"
                    ),
                }
            break

    return {"decision": "allow"}


def _run_check(cmd: list[str], cwd: Path, timeout: int = 10) -> Optional[str]:
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return f"校验超时 ({timeout}s): {' '.join(cmd)}"
    except OSError as exc:
        return f"无法执行校验命令: {exc}"
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        if len(detail) > 600:
            detail = detail[-600:]
        return detail or f"exit code {proc.returncode}"
    return None


def _collect_docstring_node_ids(tree: ast.AST) -> set[int]:
    doc_ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if (
                node.body
                and isinstance(node.body[0], ast.Expr)
                and isinstance(node.body[0].value, ast.Constant)
                and isinstance(node.body[0].value.value, str)
            ):
                doc_ids.add(id(node.body[0].value))
    return doc_ids


def _is_mutable_expr(node: Optional[ast.AST]) -> bool:
    if node is None:
        return False
    if isinstance(node, (ast.List, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp)):
        return True
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        return node.func.id in _MUTABLE_CALL_NAMES
    return False


def _is_biz_center_prod_py(rel: str) -> bool:
    rel_lower = rel.lower()
    return rel_lower.startswith("biz_center/") and rel_lower.endswith(".py") and not _is_test_path(rel)


def _check_python_code_standards(target: Path, rel: str) -> list[str]:
    """零依赖 Python AST 代码级规范实时检查（仅针对 biz_center/ 生产代码）。"""
    if not _is_biz_center_prod_py(rel):
        return []
    try:
        source = target.read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(source, filename=rel)
    except SyntaxError as exc:
        return [f"L{exc.lineno or 0}: Python 语法错误: {exc.msg}"]
    except OSError as exc:
        return [f"无法读取文件: {exc}"]

    rel_lower = rel.lower()
    violations: list[str] = []
    doc_ids = _collect_docstring_node_ids(tree)
    check_tpl_paths = rel_lower not in _TEMPLATE_PATH_EXEMPT
    is_perception_mod = rel_lower.startswith("biz_center/perception/")
    is_hot_path_mod = rel_lower.startswith(("biz_center/capabilities/", "biz_center/campaigns/"))

    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler) and node.type is None:
            violations.append(f"L{node.lineno}: 禁止裸 except:，请捕获具体异常类型（如 Exception / OSError）")
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in ("imread", "imwrite")
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "cv2"
        ):
            violations.append(
                f"L{node.lineno}: 禁止使用 cv2.{node.func.attr}()（Windows 中文路径失效），"
                "请改用 biz_center.image_io.read_image_bgr / write_image_bgr"
            )
        elif (
            check_tpl_paths
            and isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in doc_ids
            and ("config/ui/" in node.value or "config/anchors/" in node.value)
        ):
            violations.append(f"L{node.lineno}: 禁止硬编码视觉模板路径，请通过 get_template_registry() 按模板 ID 获取")
        elif is_perception_mod and isinstance(node, ast.ImportFrom) and node.module and (
            "biz_center.capabilities" in node.module or "biz_center.campaigns" in node.module
        ):
            violations.append(
                f"L{node.lineno}: perception 监控层禁止反向导入 {node.module}（须保持监控只读单向分层）"
            )
        elif is_perception_mod and isinstance(node, ast.Import) and any(
            "biz_center.capabilities" in alias.name or "biz_center.campaigns" in alias.name
            for alias in node.names
        ):
            violations.append(
                f"L{node.lineno}: perception 监控层禁止反向导入 capabilities/ 或 campaigns/ 业务层"
            )
        elif (
            is_hot_path_mod
            and isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "sleep"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, (int, float))
            and not isinstance(node.args[0].value, bool)
            and float(node.args[0].value) >= 1.0
        ):
            violations.append(
                f"L{node.lineno}: 交互/玩法热路径禁止 time.sleep({node.args[0].value}) 长盲等（>=1.0s），"
                "请改用监控快照事件等待或短阶梯轮询"
            )

    is_constants_mod = rel_lower == "biz_center/constants.py"
    public_constants_count = 0

    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            if not _PASCAL_CASE_RE.match(node.name):
                violations.append(f"L{node.lineno}: 类名 {node.name!r} 必须为 PascalCase")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            is_dunder = node.name.startswith("__") and node.name.endswith("__")
            if not is_dunder and not _SNAKE_CASE_RE.match(node.name):
                violations.append(f"L{node.lineno}: 函数名 {node.name!r} 必须为 snake_case")
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets: list[ast.AST] = list(node.targets) if isinstance(node, ast.Assign) else [node.target]
            value_node = node.value
            for tgt in targets:
                if not isinstance(tgt, ast.Name):
                    continue
                name = tgt.id
                if is_constants_mod:
                    if name.startswith("_"):
                        continue
                    public_constants_count += 1
                    if not _UPPER_SNAKE_RE.match(name):
                        violations.append(f"L{node.lineno}: constants.py 公开常量 {name!r} 必须为 UPPER_SNAKE_CASE")
                    if _is_mutable_expr(value_node):
                        violations.append(
                            f"L{node.lineno}: constants.py 常量 {name!r} 禁止使用可变容器（list/dict/set），请改用 tuple/frozenset"
                        )
                elif name in _SINGLE_SOURCE_CONSTANTS:
                    violations.append(
                        f"L{node.lineno}: 禁止重复声明跨模块公共常量 {name!r}，请从 biz_center.constants 导入"
                    )

    if is_constants_mod and public_constants_count > _MAX_GLOBAL_CONSTANTS_COUNT:
        violations.append(
            f"constants.py 公开常量数超限（当前 {public_constants_count} > 上限 {_MAX_GLOBAL_CONSTANTS_COUNT}），"
            "仅限存放跨模块公共不变事实，单模块局部阈值请移回各自模块顶部"
        )

    return violations


def handle_post_tool_use(payload: Dict[str, Any], registry: Dict[str, Any]) -> Dict[str, Any]:
    if payload.get("error"):
        return {}
    root = _resolve_workspace_root(payload)
    target = _extract_target_path(payload, root)
    if target is None or not target.is_file():
        return {}
    rel = _rel_posix(target, root)
    if rel is None:
        return {}
    conv_id = _extract_conversation_id(payload)
    if conv_id:
        _record_session_touched_file(root, conv_id, rel)
    rel_lower = rel.lower()

    # 1. Python 语法快速校验 + 实时 AST 代码规范拦截
    if rel_lower.endswith(".py") and rel_lower.startswith(_PY_COMPILE_PREFIXES):
        err = _run_check([sys.executable, "-m", "py_compile", str(target)], cwd=root, timeout=5)
        if err:
            return {"overwriteResult": f"[AGY PostToolUse Python 语法校验失败] {rel}:\n{err}"}
        ast_violations = _check_python_code_standards(target, rel)
        if ast_violations:
            body = "\n".join(f"- {item}" for item in ast_violations)
            return {"overwriteResult": f"[AGY 代码规范实时拦截] {rel}:\n{body}"}

    # 2. 指挥中心 JS 语法快速校验
    if rel_lower.startswith("biz_center/dashboard/") and rel_lower.endswith(".js"):
        node_bin = shutil.which("node")
        if node_bin:
            err = _run_check([node_bin, "--check", str(target)], cwd=root, timeout=5)
            if err:
                return {"overwriteResult": f"[AGY PostToolUse JS 语法校验失败] {rel}:\n{err}"}

    # 3. 业务中心核心 YAML 改动后跑离线资源快检
    if rel_lower.startswith("biz_center/config/") and rel_lower.endswith((".yaml", ".yml")):
        test_file = root / "biz_center" / "tests" / "test_offline_resources.py"
        if test_file.is_file():
            err = _run_check(
                [_resolve_pytest_python(), "-X", "utf8", "-m", "pytest", "-q", str(test_file)],
                cwd=root,
                timeout=15,
            )
            if err:
                return {"overwriteResult": f"[AGY PostToolUse 离线资源校验失败] {rel}:\n{err}"}

    return {}


def _list_modified_biz_center_py_files(root: Path) -> list[str]:
    git_bin = shutil.which("git")
    if not git_bin:
        return []

    # 优先适配 HAF 多仓架构（biz_center 为独立子仓，含独立 .git）；否则回退到单仓根目录查询
    biz_dir = root / "biz_center"
    if (biz_dir / ".git").exists():
        git_cwd = biz_dir
        cmd = [git_bin, "-c", "core.quotepath=false", "status", "--porcelain", "-uall"]
        path_prefix = "biz_center/"
    else:
        git_cwd = root
        cmd = [git_bin, "-c", "core.quotepath=false", "status", "--porcelain", "-uall", "--", "biz_center"]
        path_prefix = ""

    try:
        proc = subprocess.run(
            cmd,
            cwd=str(git_cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3,
        )
    except (subprocess.TimeoutExpired, OSError):
        return []
    if proc.returncode != 0:
        return []

    changed: list[str] = []
    for line in proc.stdout.splitlines():
        if len(line) < 4:
            continue
        status_code = line[:2]
        if "D" in status_code:
            continue
        raw_path = line[3:].strip()
        if " -> " in raw_path:
            raw_path = raw_path.split(" -> ", 1)[1].strip()
        if raw_path.startswith('"') and raw_path.endswith('"'):
            raw_path = raw_path[1:-1]
        norm_rel = path_prefix + raw_path.replace("\\", "/").lstrip("/")
        if _is_biz_center_prod_py(norm_rel):
            changed.append(norm_rel)
    return changed


def handle_stop(payload: Dict[str, Any], registry: Dict[str, Any]) -> Dict[str, Any]:
    """Stop 生命周期收尾门禁：拦截带违规代码交差，并严格遵守 continuationActive 防死循环。"""
    if payload.get("continuationActive"):
        return {}
    term_reason = str(payload.get("terminationReason") or "")
    if term_reason and term_reason != "NO_TOOL_CALL":
        return {}

    root = _resolve_workspace_root(payload)
    conv_id = _extract_conversation_id(payload)
    if conv_id:
        changed_files = [
            rel for rel in _load_session_touched_files(root, conv_id) if _is_biz_center_prod_py(rel)
        ]
    else:
        changed_files = _list_modified_biz_center_py_files(root)
    if not changed_files:
        return {}

    all_violations: list[str] = []
    for rel in changed_files:
        target = (root / rel).resolve()
        if not target.is_file():
            continue
        for item in _check_python_code_standards(target, rel):
            all_violations.append(f"{rel} {item}")

    if not all_violations:
        return {}

    shown = all_violations[:_MAX_STOP_VIOLATIONS_SHOWN]
    extra = len(all_violations) - len(shown)
    suffix = f"\n... 另有 {extra} 项违规未展开" if extra > 0 else ""
    return {
        "decision": "continue",
        "reason": (
            "[AGY 收尾门禁] 检测到以下文件违反代码规范，请先修复再结束：\n"
            + "\n".join(f"- {v}" for v in shown)
            + suffix
        ),
    }


def process_payload(payload: Dict[str, Any], registry_path: Path = DEFAULT_REGISTRY_PATH) -> Dict[str, Any]:
    event = str(payload.get("hookEventName") or "")
    registry = _load_registry(registry_path)
    if event == "PreToolUse":
        return handle_pre_tool_use(payload, registry)
    if event == "PostToolUse":
        return handle_post_tool_use(payload, registry)
    if event == "Stop":
        return handle_stop(payload, registry)
    return {}


def main() -> None:
    raw = sys.stdin.read().strip()
    if not raw:
        print("{}")
        return
    try:
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            print("{}")
            return
        result = process_payload(payload)
        print(json.dumps(result, ensure_ascii=False))
    except Exception as exc:
        # 钩子自身异常绝不静默放行错误输出，按事件安全返回
        if '"PreToolUse"' in raw:
            print(json.dumps({"decision": "allow", "reason": f"hook_fallback: {exc}"}, ensure_ascii=False))
        else:
            print("{}")


if __name__ == "__main__":
    main()
