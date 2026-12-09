FROM python:3.12-slim
WORKDIR /app
COPY . .
RUN python -m unittest -v test_paper_execution_bridge test_paper_replay_coordinator test_paper_competition_ledger test_paper_market_data test_paper_worker_decision test_paper_persistent_settlement test_paper_official_settlement test_paper_full_cycle test_paper_live_signal_adapter test_paper_worker_policies test_paper_recorded_strategy_research test_paper_historical_evaluation
CMD ["python", "-u", "paper_simulator_service.py"]
