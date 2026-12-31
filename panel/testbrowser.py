"""Roda DENTRO do container do teste «Abrir no navegador» (não é importado pelo painel): abre cada página num Chromium e grava um relatório JUnit.

Uma página passa quando abre, mostra o texto esperado e não solta erro de JavaScript."""
import json
import os
import time
from xml.sax.saxutils import quoteattr

from playwright.sync_api import Error, sync_playwright

BASE, PAGES = os.environ["TEST_URL"], json.loads(os.environ["TB_PAGES"])


def visit(browser, page):
    tab, errors = browser.new_page(), []
    tab.on("pageerror", lambda e: errors.append(str(e)))
    try:
        r = tab.goto(BASE + page["path"], wait_until="load", timeout=30000)
        if r and r.status >= 400:
            return f"devolveu o código {r.status}"
        if page["text"]:
            tab.get_by_text(page["text"]).first.wait_for(state="visible", timeout=10000)
        tab.wait_for_timeout(500)           # erros de scripts que rodam logo depois de abrir
        return "erro de JavaScript: " + errors[0] if errors else ""
    except Error as e:
        return f"o texto «{page['text']}» não apareceu na tela" if page["text"] and "wait_for" in str(e).lower() else str(e).splitlines()[0]
    finally:
        tab.close()


def main() -> int:
    rows, failed = [], 0
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for page in PAGES:
            t0 = time.time()
            why = visit(browser, page)
            spent, failed = time.time() - t0, failed + bool(why)
            name = f"Página {page['path']}" + (f" com «{page['text']}»" if page["text"] else "")
            print("✘" if why else "✔", name, f"({spent:.1f} s)", why)
            rows.append(f"<testcase name={quoteattr(name)} time=\"{spent:.3f}\">" + (f"<failure message={quoteattr(why)}/>" if why else "") + "</testcase>")
        browser.close()
    with open(os.path.join(os.environ["REPORT_DIR"], "junit.xml"), "w") as f:
        f.write("<testsuite>" + "".join(rows) + "</testsuite>")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
