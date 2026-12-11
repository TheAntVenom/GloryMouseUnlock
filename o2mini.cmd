@echo off
rem Runs o2mini.py with the project's Python. Example: o2mini dpi 800
"%~dp0.venv\Scripts\python.exe" "%~dp0o2mini.py" %*
