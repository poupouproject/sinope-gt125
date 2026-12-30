# Refonte de l'intégration GT125

Objectif : une intégration Home Assistant locale, configurée entièrement dans
l'interface, sans script, sans YAML et sans Neviweb.

## Décisions

- **Intégration, pas add-on.** Elle crée directement les entités, sans MQTT.
- **Protocole séparé.** `custom_components/sinope/gt125/` ne dépend pas de Home
  Assistant et pourra devenir un paquet à part.
- **Une session par appareil.** L'ancien code ouvrait une connexion par registre lu.
- **Une écriture n'est jamais répétée automatiquement.**
- **L'heure est envoyée aux appareils** au démarrage, puis aux 12 heures : les
  thermostats en ont besoin pour exécuter leur propre horaire.
- **Seulement des registres confirmés.** Un pilote publié (version 1, Hubitat ou
  openHAB) doit déjà s'en servir. Un réglage n'est offert qu'après une première lecture.
- **L'identité vient de l'emplacement, pas de l'appareil**, pour garder les mêmes
  entités après un remplacement.
- **La version 1 est reprise automatiquement** (`legacy.py`) : le YAML et les fichiers
  d'appareils sont importés, et les entités gardent leur ID. Ses services restent offerts
  (`services.py`).
- **L'auteur d'origine sera avisé si les essais sont concluants.**

## Étapes

- [x] Client asynchrone et faux GT125 pour les tests
- [x] Configuration dans l'interface
- [x] Thermostats, lumières et contrôleurs de charge
- [ ] Essais sur un vrai GT125
- [x] Réglages confirmés, sauvegarde et remplacement d'un appareil
- [ ] Trouver les registres des horaires et du plancher (lecture seule)
- [ ] Notifications en temps réel

## Questions pour l'essai réel

1. Neviweb continue-t-il de fonctionner après le jumelage local?
2. Le GT125 accepte-t-il plusieurs lectures dans une même session?
3. Combien de temps prend une lecture? (`read_ms` dans les diagnostics)

## Tests

```sh
python3 -m unittest tests/test_gt125.py
pip install pytest-homeassistant-custom-component && pytest
```

Le faux GT125 reproduit ce que le code d'origine suppose du protocole. Il ne
prouve pas le comportement du vrai.
