@echo off
setlocal
cd /d "%~dp0"
title ScopeAudit 1.0 RC1 demo
python --version
if errorlevel 1 goto missing
python tools\offline_demo.py
if errorlevel 1 goto problem
echo.
echo Done. With Git, open 10-compensation.html for the v1.0 RC1 witness search.
echo See 7-graph.html for the dependency graph and paired replay.
echo Also see 6-evaluation.html and compare 3-proof.html with 5-warm.html.
pause
exit /b 0
:missing
echo Please install Python 3.11-3.14 with pip first.
pause
exit /b 1
:problem
echo Demo failed. Check the message above and the README.
pause
exit /b 1
