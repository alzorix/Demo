FROM python:3.12-slim
WORKDIR /app
COPY Analytics_panel/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY Analytics_panel/panel ./panel
COPY launch.py Analytics_panel/seed.py ./
ENV PYTHONDONTWRITEBYTECODE=1 MODSERVICE_URL=http://modservice:8000
USER 10001:10001
CMD ["python", "launch.py", "panel"]
