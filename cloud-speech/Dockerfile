ARG VOICE_BASE
FROM ${VOICE_BASE}
USER root
RUN python -m pip install --no-cache-dir 'fastapi>=0.115,<1' 'uvicorn>=0.34,<1' 'python-multipart>=0.0.20,<1'
COPY --chown=65534:65534 --chmod=0644 speech_http.py /app/speech_http.py
USER 65534:65534
WORKDIR /app
CMD ["python", "-m", "uvicorn", "speech_http:app", "--host", "0.0.0.0", "--port", "8001", "--workers", "1"]
