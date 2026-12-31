"""Sélecteurs de la page « create_order ».

Si l'écran change, modifiez uniquement ce qui est à DROITE du signe =.
Le nom de gauche est utilisé par les scénarios : ne le changez pas.
"""
from playwright.sync_api import Page


class PageCreateOrder:
    path = ""  # adresse sans le domaine, exemple : /orders/new

    def __init__(self, page: Page):
        self.link_nouvelles_commandes = page.get_by_role("link", name="Nouvelles Commandes")
        self.field_client = page.get_by_role("textbox", name="Insérer le numéro du client professionnel")
        self.button_responsable = page.get_by_role("button", name="Responsable")
        self.button_type = page.get_by_role("button", name="Sélectionner un type...")
        self.button_objectif = page.get_by_role("button", name="Sélectionner un objectif...")
        self.field_description = page.get_by_role("textbox", name="Décrivez les objectifs spé")
        self.button_simple = page.get_by_role("button", name="Simple")
        self.button_lieu_depart = page.get_by_role("button", name="Insérer le lieu de départ")
        self.field_recherche_ville = page.get_by_role("textbox", name="Rechercher une ville...")
        self.button_lieu_arrivee = page.get_by_role("button", name="Insérer le lieu d'arrivée")
        self.field_date_depart = page.locator("input[type=\"date\"]").first
        self.field_date_retour = page.locator("input[type=\"date\"]").nth(1)
        self.checkbox_aller_retour = page.get_by_role("checkbox", name="Aller-retour")
        self.field_nombre_de_colis = page.get_by_role("spinbutton", name="Nombre de colis")
        self.button_express = page.get_by_role("button", name="Express")
        self.field_transporteur = page.get_by_role("combobox", name="Sélectionner ou saisir un")
        self.field_montant = page.get_by_role("spinbutton", name="Montant")
        self.checkbox_utilise = page.get_by_role("checkbox", name="Utilisé").first
        self.file_piece_jointe = page.get_by_label("Ajouter un ou plusieurs")
        self.button_enregistrer = page.get_by_role("button", name="Enregistrer")
        self.button_oui_envoyer = page.get_by_role("button", name="Oui, envoyer")
