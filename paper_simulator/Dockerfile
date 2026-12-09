FROM python:3.12-slim
WORKDIR /app
COPY . .
RUN python -m unittest -v test_paper_execution_bridge test_paper_replay_coordinator test_paper_competition_ledger
CMD ["python", "-u", "paper_simulator_service.py"]
