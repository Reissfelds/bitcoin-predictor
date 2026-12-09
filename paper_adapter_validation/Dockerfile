FROM python:3.12-slim
WORKDIR /app
COPY . .
RUN python -m unittest -v test_worker_export_router test_paper_competition_ledger
CMD ["python", "-m", "unittest", "-v", "test_worker_export_router", "test_paper_competition_ledger"]
