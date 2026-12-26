FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Africa/Cairo

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY bot.py ./

# مجلد البيانات: قاعدة البيانات + مفتاح التشفير + النسخ الاحتياطي + السجلات
RUN mkdir -p /app/data
VOLUME ["/app/data"]

CMD ["python", "bot.py"]
