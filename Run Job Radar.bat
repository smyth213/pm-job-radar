@echo off
cd /d "%~dp0"
py -m pip install -q requests pyyaml
py scraper.py
start "" dashboard.html
pause
