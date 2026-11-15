# Runtime image for a project's tests in the sandbox. Built by sandbox/runtime.py, which passes BASE (the policy's
# digest-pinned image) and puts two files next to this one: the project's requirements.lock, read from a fixed
# commit, and test-tools.txt. Everything is installed here, at build time and with network; runs have none.
ARG BASE
FROM ${BASE}

COPY requirements.lock test-tools.txt /deps/
RUN pip install --no-cache-dir --disable-pip-version-check --no-input --root-user-action=ignore \
        --retries 10 --timeout 60 -r /deps/requirements.lock -r /deps/test-tools.txt \
 && pip check
