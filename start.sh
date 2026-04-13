# run.sh
lsof -ti :8000 | xargs kill -9 2>/dev/null
uvicorn apps.api.bati_api.main:app --reload