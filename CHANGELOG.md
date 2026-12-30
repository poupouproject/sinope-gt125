# Changelog

Home Assistant shows these notes when an update is offered.

## 2.0.0b3

**English**

- **Import from Neviweb:** adds every device of the GT125 at once, with its name and load,
  without pushing buttons. The account is not saved.
- **Coming from the Neviweb integration (claudegel/sinope-1):** once `neviweb:` is removed
  from `configuration.yaml`, a repair offers to take over its entities with their ID and
  history. Read the steps, and what is not carried over, in the README first.
- **Connected load to use:** enter it for the thermostats that do not know their own, such
  as the Ouellet OTH3600-GA-GT, to get an estimated power.
- **Adding a device:** a thermostat is recognized, and its temperature is shown.

**Français**

- **Import de Neviweb :** ajoute d'un coup tous les appareils du GT125, avec leur nom et
  leur puissance, sans appuyer sur leurs boutons. Le compte n'est pas enregistré.
- **En provenance de l'intégration Neviweb (claudegel/sinope-1) :** une fois `neviweb:`
  retiré de `configuration.yaml`, une réparation propose de reprendre ses entités avec leur
  ID et leur historique. Lire d'abord dans le README les étapes et ce qui n'est pas repris.
- **Puissance raccordée à utiliser :** à saisir pour les thermostats qui ne la connaissent
  pas, comme le Ouellet OTH3600-GA-GT, pour obtenir une puissance estimée.
- **Ajout d'un appareil :** un thermostat est reconnu, et sa température est affichée.
