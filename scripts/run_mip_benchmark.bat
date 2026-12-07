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
set LIMITS=--total_time_limit %TIME_LIMIT% --heuristic_time_limit %HEUR_LIMIT%
if not exist "%OUT%" mkdir "%OUT%"

for %%f in ("%ROOT%\data\benchmark\*.dat") do (
    echo [CUT] %%~nxf
    python "%ROOT%\src\lip_cut.py" "%%f" %LIMITS% --excel "%OUT%\results_CUT.xlsx" --log_dir "%OUT%\logs\benchmark\CUT"
)
for %%f in ("%ROOT%\data\benchmark\*.dat") do (
    echo [CUT_Valid_ineq] %%~nxf
    python "%ROOT%\src\lip_cut.py" "%%f" --valid_ineq %LIMITS% --excel "%OUT%\results_CUT_Valid_ineq.xlsx" --log_dir "%OUT%\logs\benchmark\CUT_Valid_ineq"
)
for %%f in ("%ROOT%\data\benchmark\*.dat") do (
    echo [CUT_Heur] %%~nxf
    python "%ROOT%\src\lip_cut.py" "%%f" --use_heuristic %LIMITS% --excel "%OUT%\results_CUT_Heur.xlsx" --log_dir "%OUT%\logs\benchmark\CUT_Heur"
)
for %%f in ("%ROOT%\data\benchmark\*.dat") do (
    echo [CUT_Heur_Valid_ineq] %%~nxf
    python "%ROOT%\src\lip_cut.py" "%%f" --use_heuristic --valid_ineq %LIMITS% --excel "%OUT%\results_CUT_Heur_Valid_ineq.xlsx" --log_dir "%OUT%\logs\benchmark\CUT_Heur_Valid_ineq"
)
for %%f in ("%ROOT%\data\benchmark\*.dat") do (
    echo [FLOW] %%~nxf
    python "%ROOT%\src\lip_flow.py" "%%f" %LIMITS% --excel "%OUT%\results_FLOW.xlsx" --log_dir "%OUT%\logs\benchmark\FLOW"
)
for %%f in ("%ROOT%\data\benchmark\*.dat") do (
    echo [FLOW_Valid_ineq] %%~nxf
    python "%ROOT%\src\lip_flow.py" "%%f" --valid_ineq %LIMITS% --excel "%OUT%\results_FLOW_Valid_ineq.xlsx" --log_dir "%OUT%\logs\benchmark\FLOW_Valid_ineq"
)
for %%f in ("%ROOT%\data\benchmark\*.dat") do (
    echo [FLOW_Heur] %%~nxf
    python "%ROOT%\src\lip_flow.py" "%%f" --use_heuristic %LIMITS% --excel "%OUT%\results_FLOW_Heur.xlsx" --log_dir "%OUT%\logs\benchmark\FLOW_Heur"
)
for %%f in ("%ROOT%\data\benchmark\*.dat") do (
    echo [FLOW_Heur_Valid_ineq] %%~nxf
    python "%ROOT%\src\lip_flow.py" "%%f" --use_heuristic --valid_ineq %LIMITS% --excel "%OUT%\results_FLOW_Heur_Valid_ineq.xlsx" --log_dir "%OUT%\logs\benchmark\FLOW_Heur_Valid_ineq"
)
echo Results written to %OUT%
