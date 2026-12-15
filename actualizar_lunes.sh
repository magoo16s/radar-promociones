#!/bin/bash
cd ~/agente-promos
source ~/.bashrc 2>/dev/null
source ~/.profile 2>/dev/null
source ~/agente-anthropic/.venv/bin/activate
python3 scraper_promos.py >> ~/agente-promos/cron_lunes.log 2>&1
