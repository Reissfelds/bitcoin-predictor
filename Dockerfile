FROM python:3.12-slim
WORKDIR /app
COPY requirements-whale.txt .
RUN pip install --no-cache-dir -r requirements-whale.txt
COPY whale_shadow.py .
CMD ["python", "-u", "whale_shadow.py"]
