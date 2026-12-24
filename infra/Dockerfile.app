# The FORGE API. NOT yet built anywhere (see infra/docker-compose.yml).
FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends git docker-cli curl \
    && curl -fsSL https://deb.nodesource.com/setup_22.x | bash - && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && python -m playwright install --with-deps chromium
COPY . .
RUN npm ci --prefix templates/react-vite-tailwind
RUN useradd --create-home forge && chown -R forge /app
USER forge
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
