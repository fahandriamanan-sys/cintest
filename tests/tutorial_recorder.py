"""Joue la personne qui suit le guide : python tutorial_recorder.py <page> remplace « cintest record <page> »."""
import sys

from cintest import __main__, enregistreur


def nommer(page, nom=""):
    page.locator("[data-cintest=nom]").wait_for()
    if nom:
        page.keyboard.type(nom)
    page.keyboard.press("Enter")
    page.locator("[data-cintest=nom]").wait_for(state="detached")


def verifier(page, texte, choix, nom=""):
    page.get_by_role("button", name="Check an element").click()
    b = page.locator(texte).bounding_box()
    page.mouse.click(b["x"] + 4, b["y"] + 4)
    page.locator("[data-cintest=verifier]").get_by_role("button", name=choix).click()
    if nom:
        nommer(page, nom)


def login(page):
    page.get_by_label("Username").click()
    nommer(page)
    page.keyboard.type("demo")
    page.get_by_label("Password").click()
    nommer(page)
    page.keyboard.type("demo1234")
    page.get_by_role("button", name="Log in").click()
    page.get_by_role("heading", name="Dashboard").wait_for()
    verifier(page, "h1", "It is shown")


def new_order(page):
    page.get_by_role("link", name="New order").click()
    page.get_by_label("Customer").click()
    nommer(page)
    page.keyboard.type("Alice")
    page.get_by_label("Product").select_option("Pen")
    nommer(page)
    page.get_by_label("Quantity").click()
    nommer(page)
    page.keyboard.type("3")
    verifier(page, "#price", "Remember its value", "price")
    verifier(page, "#total", "Its value is a calculation", "total")
    page.keyboard.type("quantity * price")
    page.keyboard.press("Enter")
    page.get_by_role("button", name="Create order").click()
    page.get_by_text("Order created").wait_for()
    verifier(page, "#message", "It is shown")


def approve_order(page):
    page.get_by_role("link", name="Orders").click()
    page.get_by_role("button", name="Approve").first.click()
    page.get_by_text("Order approved").wait_for()
    verifier(page, "#message", "It is shown")


if __name__ == "__main__":
    ancien = enregistreur.enregistrer

    def enregistrer(*a, **k):
        def jouer(page):
            globals()[sys.argv[2]](page)
            page.wait_for_timeout(200)
            page.get_by_role("button", name="Finish").click()
        return ancien(*a, jouer)
    enregistreur.enregistrer = enregistrer
    __main__.main()
