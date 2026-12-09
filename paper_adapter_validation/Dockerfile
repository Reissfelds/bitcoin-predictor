FROM python:3.12-slim
WORKDIR /app
COPY . .
RUN python -m unittest -v test_worker_export_router test_paper_competition_ledger test_paper_replay_coordinator test_paper_observation_replay test_paper_market_observations test_paper_quote_observations test_paper_quote_provenance test_paper_execution_bridge test_paper_controller test_paper_controller_pipeline test_paper_live_observation_link test_paper_instruction_adapter test_paper_exchange_book
CMD ["python", "-m", "unittest", "-v", "test_worker_export_router", "test_paper_competition_ledger", "test_paper_replay_coordinator", "test_paper_observation_replay", "test_paper_market_observations", "test_paper_quote_observations", "test_paper_quote_provenance", "test_paper_execution_bridge", "test_paper_controller", "test_paper_controller_pipeline", "test_paper_live_observation_link", "test_paper_instruction_adapter", "test_paper_exchange_book"]
