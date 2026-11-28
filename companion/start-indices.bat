@echo off
title ICT-EA Indices
cd /d "%~dp0"
python -m ictea run --env .env.indices
pause
