@echo off
REM Figure 4 (Section 5.7): CUT+H+V and FLOW+H+V on the 44-instance extended
REM test bed (regenerate it with: python src\generate_instances.py).
REM
REM Usage: scripts\run_extended.bat [TIME_LIMIT] [HEUR_LIMIT]
REM        defaults: 3600 s in total, of which at most 360 s for the heuristic

setlocal
set TIME_LIMIT=%1
if "%TIME_LIMIT%"=="" set TIME_LIMIT=3600
set HEUR_LIMIT=%2
if "%HEUR_LIMIT%"=="" set HEUR_LIMIT=360
set ROOT=%~dp0..
set OUT=%ROOT%\output
if not exist "%OUT%" mkdir "%OUT%"

for %%f in ("%ROOT%\data\extended\*.dat") do (
    echo [FLOW+H+V] %%~nxf
    python "%ROOT%\src\lip_flow.py" "%%f" --use_heuristic --valid_ineq --total_time_limit %TIME_LIMIT% --heuristic_time_limit %HEUR_LIMIT% --excel "%OUT%\results_ext_FLOW_H_V.xlsx" --log_dir "%OUT%\logs\extended"
    echo [CUT+H+V] %%~nxf
    python "%ROOT%\src\lip_cut.py" "%%f" --use_heuristic --valid_ineq --total_time_limit %TIME_LIMIT% --heuristic_time_limit %HEUR_LIMIT% --excel "%OUT%\results_ext_CUT_H_V.xlsx" --log_dir "%OUT%\logs\extended"
)
echo Results written to %OUT%
