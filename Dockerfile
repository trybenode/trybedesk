FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir .
COPY samples ./samples
ENV TRYBEDESK_DB=/app/data/trybedesk.db TRYBEDESK_TRACE=/app/traces/run.jsonl \
    TRYBEDESK_KILL_FILE=/app/data/KILL TRYBEDESK_INBOX=/app/inbox
EXPOSE 8000
CMD ["sh", "-c", "python -m trybedesk seed && python -m trybedesk serve --host 0.0.0.0 --port 8000"]
