"""Projetos em Python: telas de dados, robôs, Django com banco em arquivo."""
import pytest

from panel.stackbase import Project
from panel.stackpython import detect_python

SETTINGS = "INSTALLED_APPS = ['django.contrib.staticfiles']\nSTATIC_URL = '/static/'\nDATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': BASE_DIR / 'db.sqlite3'}}\n"
MANAGE = "os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'loja.settings')\n"


def detect(tmp_path, files):
    for name, text in files.items():
        f = tmp_path / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    return detect_python(Project(tmp_path, 3000, "/", True))


@pytest.mark.parametrize("files,name,command", [
    ({"app.py": "import streamlit as st\nst.title('oi')\n"}, "Streamlit", '"streamlit", "run", "app.py", "--server.port=3000"'),
    ({"app.py": "import gradio as gr\ngr.Interface(str,'text','text').launch()\n"}, "Gradio", '"python", "app.py"'),
    ({"app.py": "from dash import Dash\napp = Dash(__name__)\n"}, "Dash", '"gunicorn", "opsteira_wsgi:application"'),
    ({"app.py": "from flask import Flask\napp = Flask(__name__)\n"}, "Flask", '"gunicorn", "app:app"'),
    ({"main.py": "from fastapi import FastAPI\napi = FastAPI()\n"}, "FastAPI", '"uvicorn", "main:api"'),
])
def test_each_kind_starts_with_its_own_command(tmp_path, files, name, command):
    s = detect(tmp_path, {"requirements.txt": "", **files})
    assert (s.name, s.web) == (name, True) and command in s.dockerfile


def test_bot_that_serves_nothing_is_a_background_program(tmp_path):
    s = detect(tmp_path, {"requirements.txt": "python-telegram-bot\n", "bot.py": "app.run_polling()\n"})
    assert s.name == "Python" and not s.web


def test_program_with_its_own_server_is_a_site(tmp_path):
    assert detect(tmp_path, {"main.py": "from http.server import HTTPServer\n"}).web


def test_django_keeps_the_file_database_and_serves_the_admin_css(tmp_path):
    s = detect(tmp_path, {"requirements.txt": "django\n", "manage.py": MANAGE, "loja/settings.py": SETTINGS})
    assert s.keeps == "db.sqlite3" and "ln -s /data/db.sqlite3 db.sqlite3" in s.dockerfile and "chown -R 10001 /data" in s.dockerfile
    assert "whitenoise" in s.dockerfile and "opsteira_wsgi:application" in s.dockerfile


def test_django_with_a_real_database_and_its_own_whitenoise_is_left_alone(tmp_path):
    conf = SETTINGS + "MIDDLEWARE=['whitenoise.middleware.WhiteNoiseMiddleware']\nSTATIC_ROOT='x'\nDATABASES={'default': dj_database_url.config()}\n"
    s = detect(tmp_path, {"requirements.txt": "django\n", "manage.py": MANAGE, "loja/settings.py": conf})
    assert not s.keeps and "loja.wsgi:application" in s.dockerfile and "collectstatic" in s.dockerfile
