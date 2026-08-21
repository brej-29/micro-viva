# Alternative run path (D18). The README leads with venv + npm because a broken image build is
# the highest-cost bug a take-home can have; this exists for reviewers who prefer one command.
FROM python:3.12-slim AS backend

WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend ./backend
COPY eval ./eval
COPY tests ./tests
COPY pytest.ini .

EXPOSE 8000
CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000"]
