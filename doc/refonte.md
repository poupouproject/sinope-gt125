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
- **L'auteur d'origine sera avisé si les essais sont concluants.**

## Étapes

- [x] Client asynchrone et faux GT125 pour les tests
- [x] Configuration dans l'interface
- [x] Thermostats, lumières et contrôleurs de charge
- [ ] Essais sur un vrai GT125
- [ ] Fonctions de la version 1 à remettre (voir le README)
- [ ] Horaires, sauvegarde et restauration, notifications en temps réel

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
