"""Versão da linguagem escolhida pelos arquivos do projeto, e o aviso de imagem que vai parar de receber correções."""
import datetime
import json
import re
from pathlib import Path

import pytest

from panel import langversions as lv
from panel.stackbase import Project

WARN_BEFORE = datetime.timedelta(days=45)


def project(tmp_path, **files):
    for name, text in files.items():
        (tmp_path / name).write_text(text if isinstance(text, str) else json.dumps(text))
    return Project(tmp_path, 3000, "/", True)


@pytest.mark.parametrize("version,spec,ok", [
    ("8.3", "^8.2", True), ("8.3", "^8.4", False), ("8.4", ">=8.4.1", True), ("8.3", "8.2.*", False), ("8.2", "8.2.*", True),
    ("8.3", "^7.4 || ^8.0", True), ("7.4", "^8.0|^7.4", True), ("8.3", "~8.2", True), ("8.4", "~8.3.0", False),
    ("22", ">=18", True), ("22", ">=18 <21", False), ("20", ">=18 <21", True), ("22", "18.x || 20.x", False), ("24", "18 - 24", True), ("22", "!=22", False),
    ("3.12", ">=3.10,<4.0", True), ("3.12", ">=3.13", False), ("3.13", "~=3.13.0", True), ("3.12", "<3.12", False), ("3.11", "<3.12", True),
    ("22", "qualquer coisa", True),
])
def test_version_ranges_are_read_like_the_package_managers_do(version, spec, ok):
    assert lv.fits(version, spec) is ok


@pytest.mark.parametrize("files,want", [
    ({}, "22"), ({".nvmrc": "v24.1.0\n"}, "24"), ({".nvmrc": "lts/iron"}, "20"), ({".nvmrc": "lts/*"}, "22"), ({".node-version": "20"}, "20"),
    ({"package.json": {"engines": {"node": ">=24"}}}, "24"), ({"package.json": {"engines": {"node": ">=18"}}}, "22"),
    ({".nvmrc": "24", "package.json": {"engines": {"node": "20"}}}, "24"), ({"package.json": {"engines": {"node": ">=99"}}}, "22"),
    ({"package.json": "[quebrado"}, "22"), ({"package.json": {"engines": ["node"]}}, "22"),
])
def test_node_version(tmp_path, files, want):
    assert lv.node(project(tmp_path, **files)) == want


@pytest.mark.parametrize("files,want", [
    ({}, "3.12"), ({".python-version": "3.13.1\n"}, "3.13"), ({"runtime.txt": "python-3.11.4"}, "3.11"),
    ({"pyproject.toml": '[project]\nrequires-python = ">=3.13"\n'}, "3.13"), ({"pyproject.toml": '[tool.poetry.dependencies]\npython = "^3.10"\n'}, "3.12"),
    ({"Pipfile": '[requires]\npython_version = "3.10"\n'}, "3.10"),
])
def test_python_version(tmp_path, files, want):
    assert lv.python(project(tmp_path, **files)) == want


def test_php_version_serves_the_project_and_every_package(tmp_path):
    lock = {"packages": [{"name": "a/a", "require": {"php": ">=8.4"}}, {"name": "b/b", "require": {"php": "^8.1"}}]}
    assert lv.php(project(tmp_path, **{"composer.json": {"require": {"php": "^8.2"}}, "composer.lock": lock})) == "8.4"
    assert lv.php(project(tmp_path, **{"composer.json": {"require": {"php": "^8.2"}}, "composer.lock": "{}"})) == "8.3"
    # pedidos que se contradizem: manda o que os pacotes instalados exigem
    assert lv.php(project(tmp_path, **{"composer.json": {"require": {"php": "8.1.*"}}, "composer.lock": lock})) == "8.4"


def test_java_above_21_uses_the_newer_jdk(tmp_path):
    assert lv.java(project(tmp_path, **{"pom.xml": "<java.version>17</java.version>"}), "pom.xml") == "21"
    assert lv.java(project(tmp_path, **{"pom.xml": "<java.version>25</java.version>"}), "pom.xml") == "25"


def test_no_default_image_is_about_to_stop_receiving_fixes():
    """Falhou? Suba a versão em panel/langversions.py e troque a data em EOL pela da versão nova (endoflife.date)."""
    old = {image: day for image, day in lv.EOL.items() if datetime.date.fromisoformat(day) - WARN_BEFORE < datetime.date.today()}
    assert not old, f"imagens que param de receber correções em menos de {WARN_BEFORE.days} dias: {old}"


def test_every_default_image_has_an_end_date():
    used = {f"node:{lv.NODE}", f"python:{lv.PYTHON}", f"php:{lv.PHP}", "nginx:" + re.search(r":([\d.]+)", lv.NGINX)[1], lv.ALPINE}
    assert used == set(lv.EOL)


def test_images_come_from_a_single_place():
    folder = Path(lv.__file__).parent
    for f in (folder / "stackdetect.py", folder / "stackmore.py", folder / "templates.py"):
        assert not [t for t in re.findall(r"nginx-unprivileged:([\w.-]+)", f.read_text()) if t not in lv.NGINX], f.name
