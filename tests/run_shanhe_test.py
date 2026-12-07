"""
自提权运行器 — 以管理员身份运行 test_shanhe_enter.py 并将输出写入日志
"""
import ctypes
import sys
import os

def is_admin():
    return ctypes.windll.shell32.IsUserAnAdmin()

if not is_admin():
    # 重新以管理员身份启动自己
    script = os.path.abspath(__file__)
    ret = ctypes.windll.shell32.ShellExecuteW(
        None, "runas", sys.executable, f'"{script}"', None, 1
    )
    if ret <= 32:
        print(f"提权失败 (error={ret})")
    else:
        print("已请求管理员权限，请在 UAC 弹窗中点击'是'")
    sys.exit(0)

# 以下代码以管理员身份运行
import subprocess
log_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "test_shanhe_log.txt")
script_path = os.path.join(os.path.dirname(__file__), "test_find_nvwa.py")

with open(log_path, "w", encoding="utf-8") as f:
    proc = subprocess.run(
        [sys.executable, script_path],
        stdout=f, stderr=subprocess.STDOUT,
        cwd=os.path.dirname(os.path.dirname(__file__)),
        timeout=300,
    )
    f.write(f"\n\nExit code: {proc.returncode}\n")

print(f"Done! Log: {log_path}")
input("Press Enter to close...")
