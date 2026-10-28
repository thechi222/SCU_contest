# Immutable linux/amd64 official Python manifest, reviewed 2026-10-27.
FROM python:3.13-slim-trixie@sha256:fea139ecc0ab98360ead50b38872df6d42cf3503bec83215461224cbef0c8269 AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/home/runtime
COPY docker/jupyter-cpu/requirements.lock /opt/runtime/requirements.lock
RUN python -m pip install --no-cache-dir --require-hashes -r /opt/runtime/requirements.lock \
    && python -m ipykernel install --prefix=/usr/local --name=python3 \
    && mkdir -p /workspace /home/runtime /run/jupyter /opt/runtime \
    && chown 65532:65532 /workspace /home/runtime /run/jupyter
COPY docker/jupyter-cpu/runtime.py docker/jupyter-cpu/provision.py docker/jupyter-cpu/probe.py docker/jupyter-cpu/check_kernel.py /opt/runtime/
COPY notebooks/kernel_protocol.py /opt/runtime/kernel_protocol.py
RUN chmod 0555 /opt/runtime/*.py && chmod 0700 /workspace /home/runtime /run/jupyter
# No privileged utilities are needed by the Python-only notebook runtime.
# Preserve package metadata: unresolved source-package advisories remain visible.
RUN find /usr -xdev -type f -perm /6000 -exec chmod a-s {} + \
    && rm -f /usr/bin/infocmp /usr/bin/mount /usr/bin/umount /usr/bin/nsenter
USER 65532:65532
WORKDIR /workspace
ENTRYPOINT ["python", "-I", "/opt/runtime/runtime.py"]

# Kept after runtime so the legacy SDK builder does not resolve fresh locks
# when explicitly building the reviewed runtime from requirements.lock.
FROM python:3.13-slim-trixie@sha256:fea139ecc0ab98360ead50b38872df6d42cf3503bec83215461224cbef0c8269 AS lock
WORKDIR /lock
RUN python -m pip install --no-cache-dir pip-tools==7.6.2
COPY docker/jupyter-cpu/requirements.in .
RUN python -m piptools compile --generate-hashes --strip-extras --no-emit-index-url --no-emit-trusted-host --output-file requirements.lock requirements.in

FROM scratch AS lock-export
COPY --from=lock /lock/requirements.lock /requirements.lock
