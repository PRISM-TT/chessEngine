# This compiler stage builds the pinned rules/search core without network access.
FROM gcc:12-bookworm AS native-build
WORKDIR /src
COPY native/ /src/native/
RUN g++ -std=c++17 -O3 -DNDEBUG -I /src/native/include \
    /src/native/src/search.cpp -o /usr/local/bin/chess-search

# Organizer must preload both parent images. Pin published digests for submission.
FROM python:3.12-slim-bookworm AS participant
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOME=/tmp
WORKDIR /app
COPY requirements.txt /app/requirements.txt
COPY vendor/wheels/ /wheels/
RUN python -m pip install --no-cache-dir --no-index --find-links=/wheels -r /app/requirements.txt \
    && rm -rf /wheels
COPY src/chess_sdk/ /app/chess_sdk/
COPY agent.py /app/agent.py
COPY search.py /app/search.py
COPY --from=native-build /usr/local/bin/chess-search /usr/local/bin/chess-search
COPY assets/ /app/assets/
USER 65532:65532
ENTRYPOINT ["python", "-m", "chess_sdk", "run", "--agent", "agent:choose"]

# Optional local fixture: both gateway and agent run inside one Linux container.
FROM participant AS local-check
USER 0:0
COPY requirements-check.txt /app/requirements-check.txt
COPY vendor/check-wheels/ /check-wheels/
RUN python -m pip install --no-cache-dir --no-index --find-links=/check-wheels -r /app/requirements-check.txt \
    && rm -rf /check-wheels
USER 65532:65532
ENTRYPOINT ["python", "-m", "chess_sdk", "check"]

# Default build produces only the participant runtime.
FROM participant AS submission
