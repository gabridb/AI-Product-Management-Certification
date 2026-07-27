@echo off
rem Start the review app on http://127.0.0.1:5000 using the project venv.
rem Works from any working directory; extra arguments are passed to app.py.
"%~dp0.venv\Scripts\python.exe" "%~dp0app.py" %*
