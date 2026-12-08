#!/bin/bash
cd "$(dirname "$0")"
( crontab -l 2>/dev/null | grep -v job-radar-daily; echo "0 7 * * * cd \"$PWD\" && python3 scraper.py # job-radar-daily" ) | crontab -
echo "Done. Your job list will refresh every day at 7:00 AM while this Mac is awake."
