FROM python:3.14-slim@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e
COPY requirements.txt /wheels/
RUN python -m pip download --require-hashes --no-deps --only-binary=:all: --dest /wheels -r /wheels/requirements.txt
RUN --network=none python -m pip install --no-index --no-cache-dir --require-hashes --find-links /wheels -r /wheels/requirements.txt
