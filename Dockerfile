FROM python:3.15-slim
WORKDIR /app
COPY pyproject.toml README.md LICENSE-MIT LICENSE-APACHE THIRD-PARTY-NOTICES.md ./
COPY src ./src
RUN pip install --no-cache-dir . && useradd --system --uid 10001 --groups dialout wtrlcd
USER wtrlcd
ENTRYPOINT ["wtrlcd"]
CMD ["run", "-c", "/config/config.toml"]
