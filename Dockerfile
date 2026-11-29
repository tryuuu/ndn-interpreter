FROM python:3.10-slim
WORKDIR /app
RUN apt-get update && apt-get install -y make time && rm -rf /var/lib/apt/lists/*
COPY . .
RUN pip install -r requirements.txt .
CMD ["ndnc", "--help"]
