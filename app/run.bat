@echo off
setlocal
cd /d E:\LocalExam\app
set LOCALEXAM_APP_DIR=E:\LocalExam\app
set LOCALEXAM_DATA_DIR=E:\LocalExam\data
set LOCALEXAM_BACKUP_DIR=E:\LocalExam\backups
set LOCALEXAM_DB=E:\LocalExam\data\exams.sqlite
set LOCALEXAM_HOST=0.0.0.0
if "%LOCALEXAM_PORT%"=="" set LOCALEXAM_PORT=3000
if "%LOCALEXAM_ADMIN_PIN%"=="" set LOCALEXAM_ADMIN_PIN=1234
if not exist "E:\LocalExam\data" mkdir "E:\LocalExam\data"
if not exist "E:\LocalExam\backups" mkdir "E:\LocalExam\backups"
python server.py
endlocal
