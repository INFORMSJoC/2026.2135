@echo off
REM Table 2 and Section EC.9: both formulations under the 2x2 factorial design
REM (heuristic warm start H, valid inequalities V) on the 23 benchmark instances.
REM
REM Usage: scripts\run_mip_benchmark.bat [TIME_LIMIT] [HEUR_LIMIT]
REM        defaults: 3600 s in total, of which at most 360 s for the heuristic

setlocal
set TIME_LIMIT=%1
if "%TIME_LIMIT%"=="" set TIME_LIMIT=3600
set HEUR_LIMIT=%2
if "%HEUR_LIMIT%"=="" set HEUR_LIMIT=360
set ROOT=%~dp0..
set OUT=%ROOT%\output
if not exist "%OUT%" mkdir "%OUT%"

call :run CUT lip_cut.py
call :run CUT_Valid_ineq lip_cut.py --valid_ineq
call :run CUT_Heur lip_cut.py --use_heuristic
call :run CUT_Heur_Valid_ineq lip_cut.py --use_heuristic --valid_ineq
call :run FLOW lip_flow.py
call :run FLOW_Valid_ineq lip_flow.py --valid_ineq
call :run FLOW_Heur lip_flow.py --use_heuristic
call :run FLOW_Heur_Valid_ineq lip_flow.py --use_heuristic --valid_ineq
echo Results written to %OUT%
exit /b 0

:run
set NAME=%1
set SOLVER=%2
set FLAGS=%3 %4
for %%f in ("%ROOT%\data\benchmark\*.dat") do (
    echo [%NAME%] %%~nxf
    python "%ROOT%\src\%SOLVER%" "%%f" %FLAGS% --total_time_limit %TIME_LIMIT% --heuristic_time_limit %HEUR_LIMIT% --excel "%OUT%\results_%NAME%.xlsx" --log_dir "%OUT%\logs\benchmark\%NAME%"
)
exit /b 0
