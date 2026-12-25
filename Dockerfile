# TODO: fix upgrade.py, install.sh

# == development image ==

FROM python:3.14-slim AS development
SHELL ["/bin/bash", "-c"]

WORKDIR /ntoj
ENV PATH="/root/.local/bin:$PATH"
COPY pyproject.toml .
RUN apt update -y \
    && apt upgrade -y \
    && DEBIAN_FRONTEND=noninteractive apt install git curl dos2unix xz-utils gcc postgresql-client libpq-dev libc-dev tzdata --no-install-suggests --no-install-recommends -y \
    && curl -sSL https://install.python-poetry.org | python3 - \
    && poetry install && poetry add coverage requests dowhen \
    && apt autoremove --purge -y gcc libpq-dev curl \
    && apt clean -y \
    && rm -rf /var/lib/apt/lists/

COPY scripts /ntoj/scripts
COPY pyproject.toml /ntoj/pyproject.toml
COPY migration /ntoj/migration
COPY src /ntoj
COPY .git /ntoj/.git

ENV DB_CONTAINER_NAME=db
RUN UNLOCK_PASSWORD_PROCESSED=$(echo "UNLOCK_PASSWORD" | poetry run python3 scripts/get_unlock_pwd.py) \
COOKIE_SEC=$(python3 -c "import sys; print(open('/dev/urandom','rb').read(32).hex())") \
&& mv /ntoj/static /ntoj/static-tmp \
&& echo -e "from zoneinfo import ZoneInfo\n\
TIMEZONE   = ZoneInfo('Asia/Taipei')\n\
PORT       = 5500\n\
REDIS_DB   = 1\n\
REDIS_HOST = 'cache'\n\
DBNAME_OJ  = 'ntoj'\n\
DBUSER_OJ  = 'ntoj'\n\
DBHOST_OJ  = 'db'\n\
DBPW_OJ    = 'ntoj'\n\
COOKIE_SEC = '${COOKIE_SEC}'\n\
SITE_TITLE = 'NTOJ-Dev'\n\
SITE_DESC  = '臺南一中資訊社自架的 OJ，主要包含高一排名賽、臺南一中校內賽、寒暑訓練習賽等題目，還會不定時舉辦比賽'\n\
can_see_code_user = [1]\n\
unlock_pwd = ${UNLOCK_PASSWORD_PROCESSED}\n\
JUDGE_SERVER_LIST = [{'name': 'NTOJ Judge Rewrite (Docker Compose)', 'url': 'ws://judge:2502/judge', 'codes_path': '/code', 'problems_path': '/problem'}]\n\
BASE_URL = '/'"\
> config-tmp.py \
&& echo -e "DB_PASSWORD=ntoj\n\
DB_CONTAINER_NAME=db\n\
ADMIN_NAME=admin\n\
ADMIN_MAIL=admin@admin\n\
ADMIN_PASSWORD=admin1234"\
> scripts/.docker-init.env \
&& echo "" > docker-dev \
&& git rev-parse HEAD > version.txt \
&& git branch --show-current >> version.txt \
&& rm -rf .git

EXPOSE 5500
CMD bash

# == release image ==

FROM python:3.14-alpine AS builder

# build python requirements
RUN apk add --no-cache curl gcc musl-dev libpq-dev build-base python3-dev linux-headers \
    && curl -sSL https://install.python-poetry.org | python3 - \
    && /root/.local/bin/poetry self add poetry-plugin-export
COPY pyproject.toml .
RUN /root/.local/bin/poetry export --without-hashes --output requirements.txt \
    && curl -sSL https://install.python-poetry.org | python3 - --uninstall \
    && pip install --user -r requirements.txt

# get git info
COPY .git .
RUN apk add --no-cache git \
    && git rev-parse HEAD > /root/version.txt \
    && git branch --show-current >> /root/version.txt

FROM python:3.14-alpine AS release
RUN apk add --no-cache postgresql17-client dos2unix tar xz tzdata
COPY --from=builder /root/.local /root/.local
COPY --from=builder /root/version.txt /ntoj/version.txt

COPY pyproject.toml /ntoj/pyproject.toml
COPY scripts /ntoj/scripts
COPY migration /ntoj/migration
COPY src /ntoj
WORKDIR /ntoj

ARG DB_PASSWORD
ARG UNLOCK_PASSWORD
ARG TIMEZONE=Asia/Taipei
ARG SITE_TITLE
ARG SITE_DESC="臺南一中資訊社自架的 OJ，主要包含高一排名賽、臺南一中校內賽、寒暑訓練習賽等題目，還會不定時舉辦比賽"
ARG ADMIN_NAME
ARG ADMIN_MAIL
ARG ADMIN_PASSWORD
ARG BASE_URL
ENV DB_CONTAINER_NAME=release-db

RUN UNLOCK_PASSWORD_PROCESSED=$(echo "${UNLOCK_PASSWORD}" | python3 scripts/get_unlock_pwd.py) \
&& COOKIE_SEC=$(python3 -c "import sys; print(open('/dev/urandom','rb').read(32).hex())") \
&& SITE_DESC_LITERAL=$(python3 -c 'import sys; print(repr(sys.argv[1]))' "${SITE_DESC}") \
&& TIMEZONE_LITERAL=$(python3 -c 'import sys; from zoneinfo import ZoneInfo; print(repr(ZoneInfo(sys.argv[1]).key))' "${TIMEZONE}") \
&& rm -rf tests \
&& rm runintegratedtest.sh runintegratedtest.py \
&& rm rununittest.sh rununittest.py upgrade.py \
&& mv /ntoj/static /ntoj/static-tmp \
&& echo -e "from zoneinfo import ZoneInfo\n\
TIMEZONE   = ZoneInfo(${TIMEZONE_LITERAL})\n\
PORT       = 5500\n\
REDIS_DB   = 1\n\
REDIS_HOST = 'release-cache'\n\
DBNAME_OJ  = 'ntoj'\n\
DBUSER_OJ  = 'ntoj'\n\
DBHOST_OJ  = 'release-db'\n\
DBPW_OJ    = '${DB_PASSWORD}'\n\
COOKIE_SEC = '${COOKIE_SEC}'\n\
SITE_TITLE = '${SITE_TITLE}'\n\
can_see_code_user = [1]\n\
unlock_pwd = ${UNLOCK_PASSWORD_PROCESSED}\n\
JUDGE_SERVER_LIST = [{'name': 'NTOJ Judge Rewrite (Docker Compose)', 'url': 'ws://release-judge:2502/judge', 'codes_path': '/code', 'problems_path': '/problem'}]\n\
BASE_URL = '${BASE_URL}'"\
> config-tmp.py \
&& printf 'SITE_DESC = %s\n' "${SITE_DESC_LITERAL}" >> config-tmp.py \
&& echo -e "DB_PASSWORD=${DB_PASSWORD}\n\
ADMIN_NAME=${ADMIN_NAME}\n\
ADMIN_MAIL=${ADMIN_MAIL}\n\
ADMIN_PASSWORD=${ADMIN_PASSWORD}"\
> scripts/.docker-init.env \
&& echo "" > docker-release

EXPOSE 5500
CMD /ntoj/scripts/runserver.sh
