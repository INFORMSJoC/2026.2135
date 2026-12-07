@echo off
REM Table 3 (Section 5.8): all six MIP models on the 144-instance test bed of
REM Matsypura et al. (2019): our CUT+H+V and FLOW+H+V, and the four literature
REM formulations run as published.
REM
REM Usage: scripts\run_matsypura2019.bat [TIME_LIMIT] [HEUR_LIMIT]
REM        defaults: 3600 s in total, of which at most 360 s for the heuristic

setlocal
set TIME_LIMIT=%1
if "%TIME_LIMIT%"=="" set TIME_LIMIT=3600
set HEUR_LIMIT=%2
if "%HEUR_LIMIT%"=="" set HEUR_LIMIT=360
set ROOT=%~dp0..
set OUT=%ROOT%\output
set LOGS=%OUT%\logs\matsypura2019
if not exist "%OUT%" mkdir "%OUT%"

for %%f in ("%ROOT%\data\matsypura2019\*.dat") do (
    echo [FLOW+H+V] %%~nxf
    python "%ROOT%\src\lip_flow.py" "%%f" --use_heuristic --valid_ineq --total_time_limit %TIME_LIMIT% --heuristic_time_limit %HEUR_LIMIT% --excel "%OUT%\results_matsypura2019_FLOW_H_V.xlsx" --log_dir "%LOGS%"
    echo [CUT+H+V] %%~nxf
    python "%ROOT%\src\lip_cut.py" "%%f" --use_heuristic --valid_ineq --total_time_limit %TIME_LIMIT% --heuristic_time_limit %HEUR_LIMIT% --excel "%OUT%\results_matsypura2019_CUT_H_V.xlsx" --log_dir "%LOGS%"
    for %%M in (walk bokler cut cec) do (
        echo [%%M] %%~nxf
        python "%ROOT%\src\lip_literature.py" "%%f" --model %%M --total_time_limit %TIME_LIMIT% --excel "%OUT%\results_matsypura2019_literature.xlsx" --log_dir "%LOGS%"
    )
)
echo Results written to %OUT%
