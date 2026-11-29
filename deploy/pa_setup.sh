#!/bin/bash
# PythonAnywhere free-tier demo setup (SQLite, synchronous tasks). Run from a Bash console after cloning.
set -e
U=$(whoami); cd ~/omnireply
python3.12 -m venv ~/venv-omni
. ~/venv-omni/bin/activate
pip install -q -r requirements-demo.txt
SK=$(python -c "import secrets;print(secrets.token_urlsafe(50))")
cat > ~/omnireply/.env.pa <<EOT
SECRET_KEY=$SK
DEPLOYMENT_MODE=demo-hosted
PUBLIC_BASE_URL=https://$U.pythonanywhere.com
ALLOWED_HOSTS=$U.pythonanywhere.com
CSRF_TRUSTED_ORIGINS=https://$U.pythonanywhere.com
SQLITE_PATH=/home/$U/omnireply/db.sqlite3
STATIC_ROOT=/home/$U/omnireply/staticfiles
MEDIA_ROOT=/home/$U/omnireply/media
EOT
set -a; . ~/omnireply/.env.pa; set +a
python manage.py migrate -v0
python manage.py createcachetable
python manage.py collectstatic --noinput -v0
cat > ~/omnireply/deploy/wsgi_pa.py <<EOT
import os, sys
for line in open('/home/$U/omnireply/.env.pa'):
    if '=' in line:
        k, v = line.strip().split('=', 1); os.environ.setdefault(k, v)
sys.path.insert(0, '/home/$U/omnireply')
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
from django.core.wsgi import get_wsgi_application
application = get_wsgi_application()
EOT
echo SETUP_DONE
