FROM python:3.12-slim
WORKDIR /app
COPY . .
RUN python -m unittest -v test_worker_export_router test_paper_competition_ledger test_paper_replay_coordinator test_paper_observation_replay
CMD ["python", "-m", "unittest", "-v", "test_worker_export_router", "test_paper_competition_ledger", "test_paper_replay_coordinator", "test_paper_observation_replay"]
