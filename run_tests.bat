@echo off
rem Runs all tests. They use temporary folders and a fake GitHub on this computer; nothing is sent to GitHub.
cd /d "%~dp0tests"
python check_imports_and_names.py || goto failed
python test_auth_api_releases_git.py || goto failed
python test_issues_pulls_assets_git.py || goto failed
python test_files_accounts.py || goto failed
python test_addon_store.py || goto failed
python test_more_features.py || goto failed
python test_credentials_windows.py || goto failed
python test_uploads.py || goto failed
python test_send.py || goto failed
python test_orgs.py || goto failed
python test_contribute.py || goto failed
python test_localwork.py || goto failed
python test_gitsetup.py || goto failed
python test_signin_kept.py || goto failed
python test_keys.py || goto failed
python test_windows.py || goto failed
set TEST_LANG=kn
python test_windows.py || goto failed
set TEST_LANG=
echo.
echo ALL TESTS PASSED
pause
exit /b 0
:failed
echo.
echo A TEST FAILED
pause
exit /b 1
