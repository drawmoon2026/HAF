# Wrapper to run test script elevated and capture output
$scriptPath = "D:\project\HAF\tests\test_shanhe_enter.py"
$logPath = "D:\project\HAF\data\test_shanhe_log.txt"

# Modify the script to auto-continue (no input() pause) and log to file
$pyCmd = @"
import sys
sys.stdout = open(r'$logPath', 'w', encoding='utf-8')
sys.stderr = sys.stdout
exec(open(r'$scriptPath', encoding='utf-8').read().replace("input()", "pass"))
"@

Start-Process -FilePath "python" -ArgumentList "-c", $pyCmd -Verb RunAs -Wait
