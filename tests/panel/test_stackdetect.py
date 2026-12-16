from panel.stackdetect import detect


def test_detects_multiple_stacks(tmp_path):
    (tmp_path / "requirements.txt").write_text("fastapi")
    (tmp_path / "package.json").write_text("{}")
    assert detect(tmp_path) == [
        {"stack": "Python", "files": ["requirements.txt"]},
        {"stack": "Node.js", "files": ["package.json"]},
    ]


def test_unknown_and_java(tmp_path):
    assert detect(tmp_path) == []
    (tmp_path / "pom.xml").write_text("<project />")
    assert detect(tmp_path) == [{"stack": "Java", "files": ["pom.xml"]}]
