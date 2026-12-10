@echo off
setlocal
chcp 65001 >nul
title Macro DMO - criando o executavel
cd /d "%~dp0"
set "ROOT=%~dp0"

echo ============================================================
echo   Macro DMO - criando o executavel (MacroDMO\MacroDMO.exe)
echo ============================================================
echo.

rem --- Python a usar: .venv do projeto, senao o "py", senao o "python" do PATH
set "PY="
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if not defined PY (
    where py >nul 2>nul && set "PY=py -3"
)
if not defined PY (
    where python >nul 2>nul && set "PY=python"
)
if not defined PY (
    echo [ERRO] Python nao encontrado. Instale o Python do python.org e marque "Add Python to PATH".
    goto fim
)
echo Python: %PY%
%PY% --version
echo.

echo [1/4] Instalando/atualizando PyInstaller e as dependencias...
%PY% -m pip install --upgrade pyinstaller -r requirements.txt
if errorlevel 1 (
    echo [ERRO] Falha ao instalar as dependencias. Veja a mensagem acima.
    goto fim
)

rem --- OCR do CAPTCHA (ddddocr) entra no executavel se estiver instalado neste Python
set "OCR="
%PY% -c "import ddddocr" >nul 2>nul
if not errorlevel 1 (
    set "OCR=--collect-all ddddocr --collect-all onnxruntime"
    echo ddddocr encontrado: a leitura do CAPTCHA sera incluida.
) else (
    echo ddddocr NAO encontrado: o executavel funciona, mas sem leitura sugerida do CAPTCHA.
    echo   Para incluir: %PY% -m pip install -r requirements-ocr.txt  e rode este arquivo de novo.
)
echo.

echo [2/4] Fechando uma versao antiga aberta (se houver)...
taskkill /im MacroDMO.exe /f >nul 2>nul

echo [3/4] Gerando o executavel (pode levar alguns minutos)...
%PY% -m PyInstaller --noconfirm --clean --windowed --name MacroDMO ^
    --icon "%ROOT%assets\icone.ico" ^
    --add-data "%ROOT%assets;assets" ^
    --add-data "%ROOT%templates;templates" ^
    --hidden-import dmo_macro.gui.app ^
    --distpath "%ROOT%." --workpath "%ROOT%build\pyinstaller" --specpath "%ROOT%build" ^
    %OCR% "%ROOT%main.py"
if errorlevel 1 (
    echo [ERRO] O PyInstaller falhou. Veja a mensagem acima.
    goto fim
)
if not exist "MacroDMO\MacroDMO.exe" (
    echo [ERRO] O executavel nao foi gerado.
    goto fim
)

echo [4/4] Criando o atalho "Macro DMO" na Area de Trabalho...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$d=[Environment]::GetFolderPath('Desktop'); $s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d 'Macro DMO.lnk')); $s.TargetPath='%ROOT%MacroDMO\MacroDMO.exe'; $s.WorkingDirectory='%ROOT%'; $s.IconLocation='%ROOT%assets\icone.ico'; $s.Description='Macro DMO'; $s.Save()"

echo.
echo ============================================================
echo   PRONTO!
echo   Executavel: %ROOT%MacroDMO\MacroDMO.exe
echo   Atalho:     "Macro DMO" na Area de Trabalho
echo.
echo   A configuracao, os modelos e os logs continuam nesta pasta
echo   (config\, templates\, logs\) - os mesmos da versao em Python.
echo   Nao mova o MacroDMO.exe para fora da pasta MacroDMO.
echo ============================================================

:fim
echo.
pause
