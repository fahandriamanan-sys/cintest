"""Sélecteurs de la page « login ».

Si l'écran change, modifiez uniquement ce qui est à DROITE du signe =.
Le nom de gauche est utilisé par les scénarios : ne le changez pas.
"""
from playwright.sync_api import Page


class PageLogin:
    path = "/auth/"  # adresse sans le domaine, exemple : /orders/new

    def __init__(self, page: Page):
        self.field_session = page.get_by_role("textbox", name="Session")
        self.field_password = page.get_by_role("textbox", name="Mot de passe")
        self.button_se_connecter = page.get_by_role("button", name="Se connecter")
        self.title_tableau_de_bord = page.get_by_role("heading", name="Tableau de bord")
