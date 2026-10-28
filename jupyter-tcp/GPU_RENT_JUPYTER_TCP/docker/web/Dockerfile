FROM python:3.13-slim-trixie@sha256:fea139ecc0ab98360ead50b38872df6d42cf3503bec83215461224cbef0c8269
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DJANGO_SETTINGS_MODULE=config.jupyter_settings DJANGO_DEBUG=0
WORKDIR /app
COPY requirements-web.lock /app/requirements-web.lock
RUN python -m pip install --no-cache-dir --require-hashes -r /app/requirements-web.lock \
    && mkdir /state /secrets && chown 10001:10001 /state /secrets \
    && chmod 0700 /state /secrets
COPY . /app/
RUN find /usr -xdev -type f -perm /6000 -exec chmod a-s {} + \
    && rm -f /usr/bin/infocmp /usr/bin/mount /usr/bin/umount /usr/bin/nsenter
USER 10001:10001
ENTRYPOINT ["python","-I","/app/docker/web/serve.py"]
