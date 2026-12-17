FROM python:3.11-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
COPY requirements.txt .
RUN pip install --upgrade pip && pip install --prefer-binary -r requirements.txt
COPY . .
RUN chmod +x start.sh
CMD ["sh", "start.sh"]
