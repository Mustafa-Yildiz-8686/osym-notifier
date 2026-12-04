FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 OSYMBOT_HOME=/app
WORKDIR /app
COPY requirements.lock ./
RUN pip install --no-cache-dir --disable-pip-version-check -r requirements.lock
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir --disable-pip-version-check --no-deps . \
    && mkdir -p data && chown 1000:1000 data
COPY config ./config
# uid 1000: bağlanan data/ klasöründeki dosyalar bilgisayardaki kullanıcıya ait olsun
USER 1000:1000
EXPOSE 3201
CMD ["python", "-m", "osymbot", "serve", "--host", "0.0.0.0", "--port", "3201"]
