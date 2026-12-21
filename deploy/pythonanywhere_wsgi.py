# WSGI file for PythonAnywhere (copy its contents into the WSGI file of your web app).
# Replace YOUR_USERNAME, and choose your own passwords and secret key.
# These secrets live only on the server; never put them in GitHub.
import os
import sys

path = "/home/YOUR_USERNAME/intze_tank_engine/src"
if path not in sys.path:
    sys.path.insert(0, path)
os.chdir(path)          # the app reads and writes its files (models, project state) in src

os.environ["INTZE_SECRET_KEY"] = "type-a-long-random-sentence-here"
os.environ["INTZE_PASSWORD_MANAGER"] = "choose-a-manager-password"
os.environ["INTZE_PASSWORD_SITE"] = "choose-a-site-password"
# The client account keeps its demo password (Client@123) so teachers can look around (view only).

from app import app as application  # noqa: E402
