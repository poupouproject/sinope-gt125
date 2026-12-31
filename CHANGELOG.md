# Changelog

Home Assistant shows these notes when an update is offered.

## 2.0.0b3

**English**

- **Import from Neviweb:** adds every device of the GT125 at once, with its name and load,
  without pushing buttons.
- **Stay connected to Neviweb (optional):** floor temperature and limits, Eco Sinopé,
  energy, auxiliary heat, cycles, indicators, away mode and signal, each with its own
  setting. The control stays local. The account is then saved in Home Assistant.
- **Schedule of a thermostat:** change it in *Configure*, day by day, and copy a day.
- **Coming from the Neviweb integration (claudegel/sinope-1):** once `neviweb:` is removed
  from `configuration.yaml`, a repair offers to take over its entities with their ID and
  history. Read the steps, and what is not carried over, in the README first.
- **Connected load to use:** enter it for the thermostats that do not know their own, such
  as the Ouellet OTH3600-GA-GT, to get an estimated power.
- **Adding a device:** a thermostat is recognized, and its temperature is shown.

**Français**

- **Import de Neviweb :** ajoute d'un coup tous les appareils du GT125, avec leur nom et
  leur puissance, sans appuyer sur leurs boutons.
- **Rester connecté à Neviweb (facultatif) :** température et limites de plancher, Éco
  Sinopé, énergie, chauffage auxiliaire, cycles, voyants, mode absence et signal, chacun
  avec son réglage. Le contrôle reste local. Le compte est alors enregistré dans Home
  Assistant.
- **Horaire d'un thermostat :** se change dans *Configurer*, jour par jour, avec copie
  d'un jour.
- **En provenance de l'intégration Neviweb (claudegel/sinope-1) :** une fois `neviweb:`
  retiré de `configuration.yaml`, une réparation propose de reprendre ses entités avec leur
  ID et leur historique. Lire d'abord dans le README les étapes et ce qui n'est pas repris.
- **Puissance raccordée à utiliser :** à saisir pour les thermostats qui ne la connaissent
  pas, comme le Ouellet OTH3600-GA-GT, pour obtenir une puissance estimée.
- **Ajout d'un appareil :** un thermostat est reconnu, et sa température est affichée.
