# One tiny relay per authorised target. It is the ONLY thing a sandbox can reach.
ARG BASE_IMAGE=python:3.12-alpine
FROM ${BASE_IMAGE}
COPY relay.py /relay.py
USER 65534:65534
ENTRYPOINT ["python", "-I", "-u", "/relay.py"]
