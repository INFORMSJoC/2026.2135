@echo off
REM Figure 2 and Section EC.3: the multi-strategy heuristic (with post-processing)
REM on the 23 benchmark instances.
REM
REM Usage: scripts\run_heuristic.bat [TIME_LIMIT]     (default: 360 s per instance)

setlocal
set TIME_LIMIT=%1
if "%TIME_LIMIT%"=="" set TIME_LIMIT=360
set ROOT=%~dp0..
set OUT=%ROOT%\output
if not exist "%OUT%" mkdir "%OUT%"

for %%f in ("%ROOT%\data\benchmark\*.dat") do (
    echo [heuristic] %%~nxf
    python "%ROOT%\scripts\run_heuristic_only.py" "%%f" --time_limit %TIME_LIMIT% --excel "%OUT%\results_heuristic.xlsx"
)
echo Results written to %OUT%
