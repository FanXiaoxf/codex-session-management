@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
if /i "%~1"=="--preflight" (
    call ".\Puppy-Python.cmd" -B -X utf8 verify_cycle.py --preflight
    if errorlevel 1 exit /b 1
    exit /b 0
)
echo Puppy 官方桌面人工审批复测
echo 请先在 Codex 中打开本项目的普通聊天。开始后会自动打开「Puppy 人工审批实测」或旧名会话。
echo 请在官方测试会话里选择当前聊天的「请求批准」，然后在该聊天发送下方指令。
echo 如果提示会改动全局设置，请取消。等 Puppy 自动跳转后，手动拒绝。
echo.
echo 只用 exec_command 运行一次 Get-Date，传 sandbox_permissions=require_escalated，请我拒绝，不设置规则，不重试。
echo.
echo 等待新轮次最多约 4 分钟，关闭实测浮窗可停止检测。按任意键开始。
pause >nul
call ".\Puppy-Python.cmd" -B -u -X utf8 verify_cycle.py --composer
if errorlevel 1 (
    echo 没有获得完整的原生人工审批证据。请查看上面的状态。
) else (
    echo 官方桌面人工审批复测通过。
)
pause
