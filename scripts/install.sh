#!/bin/bash
set -eo pipefail

# Env
set -o allexport
source .env set
set +o allexport

if [ -z $INSTALL_DIR ]; then
	INSTALL_DIR=/srv
fi

if [ -z $REDIS_DB ]; then
	REDIS_DB=1
fi

if [ -z $REDIS_HOST ]; then
    REDIS_HOST="localhost"
fi

if [ -z $PORT ]; then
	PORT=5500
fi

if [ -z $DBHOST_OJ ]; then
    DBHOST_OJ="localhost"
fi

if [ -z $DB_NAME ]; then
	DB_NAME=ntoj
fi

if [ -z $DB_USERNAME ]; then
	DB_USERNAME=ntoj
fi

if [ -z $DB_PASSWORD ]; then
	DB_PASSWORD=DB_PASSWORD
fi

if [ -z $UNLOCK_PWD ]; then
	UNLOCK_PWD=UNLOCK_PASSWORD
fi

if [ -z $ADMIN_NAME ]; then
	ADMIN_NAME=admin
fi

if [ -z $ADMIN_MAIL ]; then
	ADMIN_MAIL=admin@admin
fi

if [ -z $ADMIN_PASSWORD ]; then
	ADMIN_PASSWORD=admin1234
fi

if [ -z "${SITE_TITLE}" ]; then
    SITE_TITLE="New TNFSH Online Judge"
fi

if [ -z "${SITE_DESC}" ]; then
    SITE_DESC="臺南一中資訊社自架的 OJ，主要包含高一排名賽、臺南一中校內賽、寒暑訓練習賽等題目，還會不定時舉辦比賽"
fi

TIMEZONE=${TIMEZONE:-Asia/Taipei}

if [ ! -d $INSTALL_DIR ]; then
    echo "$INSTALL_DIR does not exist."
    exit
fi

if [ -z $BASE_URL ]; then
    BASE_URL="/"
fi


# Update and upgrade
sudo apt update -y
sudo apt upgrade -y

# Create Directory
sudo mkdir -p ${INSTALL_DIR}/ntoj

sudo chown $USER ${INSTALL_DIR}/ntoj

# Create log file and directory
sudo mkdir -p /var/log/ntoj/
sudo touch /var/log/ntoj/access.log
sudo chown $USER /var/log/ntoj/
sudo chown $USER /var/log/ntoj/access.log

# Install PostgreSQL
sudo apt install -y wget gpg git
sudo wget -O- https://www.postgresql.org/media/keys/ACCC4CF8.asc | gpg --dearmor | sudo tee /usr/share/keyrings/postgresql.gpg
echo deb [arch=amd64 signed-by=/usr/share/keyrings/postgresql.gpg] http://apt.postgresql.org/pub/repos/apt/ $(lsb_release -cs)-pgdg main | sudo tee /etc/apt/sources.list.d/postgresql.list
sudo apt update -y
sudo apt install -f -y postgresql-15 postgresql-client-15
sudo systemctl enable --now postgresql.service

sudo sed -i 's/peer/trust/' /etc/postgresql/15/main/pg_hba.conf
sudo systemctl restart postgresql.service
sudo -u postgres psql <<<"CREATE ROLE ${DB_USERNAME} LOGIN PASSWORD '${DB_PASSWORD}';"
sudo -u postgres createdb ${DB_NAME}
## PostgreSQL 15 or upper
sudo -u postgres psql <<<"GRANT ALL ON DATABASE ${DB_NAME} TO ${DB_USERNAME};"
sudo -u postgres psql <<<"ALTER DATABASE ${DB_NAME} OWNER TO ${DB_USERNAME};"

## Replace db username and db name
sed -i "s/db_username/${DB_USERNAME}/g" ./oj.sql
sed -i "s/db_name/${DB_NAME}/g" ./oj.sql

## Setup db
sudo cp ./oj.sql /var/lib/postgresql/oj.sql
sudo chown postgres /var/lib/postgresql/oj.sql
sudo chmod 644 /var/lib/postgresql/oj.sql
PGPASSWORD=${DB_PASSWORD} sudo -u postgres psql -U ${DB_USERNAME} -d ${DB_NAME} -f /var/lib/postgresql/oj.sql
sudo rm /var/lib/postgresql/oj.sql

# Install Python3 & Poetry
sudo apt install -y python3 python3-pip dos2unix curl tzdata
curl -sSL https://install.python-poetry.org | python3 -

# NTOJ
cp -r ../src/* ${INSTALL_DIR}/ntoj/
cp ../pyproject.toml ${INSTALL_DIR}/ntoj/
CURRENT_PWD=$(pwd)
cd ${INSTALL_DIR}/ntoj/
$HOME/.local/bin/poetry install
cd $CURRENT_PWD
git rev-parse HEAD > ${INSTALL_DIR}/ntoj/version.txt
git branch --show-current >> ${INSTALL_DIR}/ntoj/version.txt

# Install Redis
sudo apt -y install redis
sudo systemctl enable --now redis-server.service

# Create config.py
sudo apt -y install xxd
cd ${INSTALL_DIR}/ntoj/
COOKIE_SEC=$(head -c 32 /dev/urandom | xxd -ps -c 128)
UNLOCK_PWD=$($HOME/.local/bin/poetry run python3 ${CURRENT_PWD}/get_unlock_pwd.py <<<${UNLOCK_PASSWORD})
SITE_DESC_LITERAL=$(python3 -c 'import sys; print(repr(sys.argv[1]))' "${SITE_DESC}")
TIMEZONE_LITERAL=$(python3 -c 'import sys; from zoneinfo import ZoneInfo; print(repr(ZoneInfo(sys.argv[1]).key))' "${TIMEZONE}")
cat <<EOF | tee ${INSTALL_DIR}/ntoj/config.py >/dev/null
from zoneinfo import ZoneInfo
TIMEZONE   = ZoneInfo(${TIMEZONE_LITERAL})
PORT       = '${PORT}'
REDIS_DB   = '${REDIS_DB}'
REDIS_DB   = '${REDIS_HOST}'
DBHOST_OJ  = '${DBHOST_OJ}'
DBNAME_OJ  = '${DB_NAME}'
DBUSER_OJ  = '${DB_USERNAME}'
DBPW_OJ    = '${DB_PASSWORD}'
COOKIE_SEC = '${COOKIE_SEC}'
SITE_TITLE = '${SITE_TITLE}'
SITE_DESC  = ${SITE_DESC_LITERAL}
can_see_code_user = [1]
unlock_pwd = ${UNLOCK_PWD}
JUDGE_SERVER_LIST = []
BASE_URL = '${BASE_URL}'
EOF
echo "" > ${INSTALL_DIR}/ntoj/installation-script

# Create default administrator account
cp ${INSTALL_DIR}/ntoj/config.py ${CURRENT_PWD}/config.py
$HOME/.local/bin/poetry run python3 ${CURRENT_PWD}/add_admin.py ${ADMIN_NAME} ${ADMIN_PASSWORD} ${ADMIN_MAIL}
cd ${CURRENT_PWD}
rm config.py

# Run migration
cd ../migration
cp ${INSTALL_DIR}/ntoj/config.py ./config.py
$HOME/.local/bin/poetry -P ${INSTALL_DIR}/ntoj run python3 migration.py
rm config.py
