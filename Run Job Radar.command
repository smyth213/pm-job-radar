#!/bin/bash
cd "$(dirname "$0")"
python3 -m pip install -q requests pyyaml 2>/dev/null || python3 -m pip install -q --break-system-packages requests pyyaml
python3 scraper.py && open dashboard.html
