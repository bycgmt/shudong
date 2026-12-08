FROM python:3.12-alpine

# 中文/时区/日志表现 + 容器化运行所需的默认环境
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TZ=Asia/Shanghai \
    UGNOTE_NO_BROWSER=1 \
    UGNOTE_HOST=0.0.0.0 \
    UGNOTE_PORT=8899 \
    UGNOTE_DATA_DIR=/data \
    UGNOTE_LOGS_DIR=/logs \
    UGNOTE_OUTPUT_DIR=/out \
    UGNOTE_CONV_DIR=/conv

# alpine 默认不带时区库，缺了日志标题的日期会按 UTC 算，差 8 小时
RUN apk add --no-cache tzdata \
 && cp /usr/share/zoneinfo/$TZ /etc/localtime \
 && echo "$TZ" > /etc/timezone

WORKDIR /app

COPY app.py storage.py exporters.py importers.py ugnote_lib.py wechat.py qrlib.py aes_ecb.py ./
COPY static ./static

RUN mkdir -p /data /logs /out /conv
VOLUME ["/data", "/logs", "/out", "/conv"]
EXPOSE 8899

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:%s/api/health' % os.environ.get('UGNOTE_PORT','8899'), timeout=3)" || exit 1

CMD ["python", "app.py"]
