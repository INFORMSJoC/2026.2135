@echo off
REM Figure 3 (Section 5.6): the four re-implemented literature formulations on
REM the 23 benchmark instances, run as published (no heuristic warm start).
REM   walk    IP3c of Matsypura et al. (2019)
REM   bokler  edge model of Bokler et al. (2020)
REM   cut     cutset model of Marzo et al. (2022)
REM   cec     cycle-elimination model of Marzo et al. (2022)
REM
REM Usage: scripts\run_literature.bat [TIME_LIMIT]     (default: 3600 s)

setlocal
set TIME_LIMIT=%1
if "%TIME_LIMIT%"=="" set TIME_LIMIT=3600
set ROOT=%~dp0..
set OUT=%ROOT%\output
if not exist "%OUT%" mkdir "%OUT%"

for %%f in ("%ROOT%\data\benchmark\*.dat") do (
    for %%M in (walk bokler cut cec) do (
        echo [%%M] %%~nxf
        python "%ROOT%\src\lip_literature.py" "%%f" --model %%M --total_time_limit %TIME_LIMIT% --excel "%OUT%\results_literature.xlsx" --log_dir "%OUT%\logs\literature"
    )
)
echo Results written to %OUT%
