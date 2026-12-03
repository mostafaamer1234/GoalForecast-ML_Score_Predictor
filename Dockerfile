# GoalForecast API (also used, with a different command, to download data and train).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    GOALFORECAST_DATA_DIR=/var/lib/goalforecast/data \
    GOALFORECAST_MODEL_DIR=/var/lib/goalforecast/models \
    GOALFORECAST_REPORT_DIR=/var/lib/goalforecast/reports \
    MPLCONFIGDIR=/tmp/matplotlib

# XGBoost needs the OpenMP runtime.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY pyproject.toml README.md ./
COPY goalforecast ./goalforecast
RUN pip install --no-deps .

RUN useradd --create-home --uid 10001 app \
    && mkdir -p /var/lib/goalforecast/data /var/lib/goalforecast/models /var/lib/goalforecast/reports \
    && chown -R app /var/lib/goalforecast
USER app

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status == 200 else 1)"

CMD ["uvicorn", "goalforecast.api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
