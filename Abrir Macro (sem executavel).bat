@echo off
rem Abre a interface do Macro DMO direto pelo Python, sem VS Code e sem janela de terminal.
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" main.py %*
    exit /b
)
where pyw >nul 2>nul && (start "" pyw -3 main.py %* & exit /b)
where pythonw >nul 2>nul && (start "" pythonw main.py %* & exit /b)
echo Python nao encontrado. Instale o Python do python.org e marque "Add Python to PATH".
pause
