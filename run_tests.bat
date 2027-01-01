@echo off
rem Runs all tests. They use temporary folders and a fake GitHub on this computer; nothing is sent to GitHub.
rem The full output goes to test_output.txt in this folder; this window shows only the result.
if "%~1"=="__logged" goto :tests
set "PYTHONIOENCODING=utf-8"
set "PYTHONUNBUFFERED=1"
call "%~f0" __logged > "%~dp0test_output.txt" 2>&1
set "RESULT=%errorlevel%"
echo.
if "%RESULT%"=="0" (echo ALL TESTS PASSED) else (echo A TEST FAILED & findstr /b /c:"FAILED:" "%~dp0test_output.txt")
echo The full output is in test_output.txt.
pause
exit /b %RESULT%

:tests
cd /d "%~dp0tests"
call :run check_imports_and_names.py || exit /b 1
call :run test_auth_api_releases_git.py || exit /b 1
call :run test_issues_pulls_assets_git.py || exit /b 1
call :run test_files_accounts.py || exit /b 1
call :run test_addon_store.py || exit /b 1
call :run test_more_features.py || exit /b 1
call :run test_credentials_windows.py || exit /b 1
call :run test_uploads.py || exit /b 1
call :run test_send.py || exit /b 1
call :run test_orgs.py || exit /b 1
call :run test_contribute.py || exit /b 1
call :run test_localwork.py || exit /b 1
call :run test_merged_branches.py || exit /b 1
call :run test_gitsetup.py || exit /b 1
call :run test_signin_kept.py || exit /b 1
call :run test_website.py || exit /b 1
call :run test_keys.py || exit /b 1
call :run test_column_keys.py || exit /b 1
call :run test_windows.py || exit /b 1
call :run test_store_window.py || exit /b 1
call :run test_context_menus.py || exit /b 1
set TEST_LANG=kn
call :run test_windows.py "in Kannada" || exit /b 1
set TEST_LANG=
exit /b 0

:run
echo.
echo ===== %~1 %~2
python %1
if errorlevel 1 (echo FAILED: %~1 %~2& exit /b 1)
exit /b 0
