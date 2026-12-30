# Refonte de l'intégration GT125

Objectif : une intégration Home Assistant locale, configurée entièrement dans
l'interface, sans script, sans YAML et sans Neviweb.

## Décisions

- **Intégration, pas add-on.** Elle crée directement les entités, sans MQTT.
- **Protocole séparé.** `custom_components/sinope/gt125/` ne dépend pas de Home
  Assistant et pourra devenir un paquet à part.
- **Une session pour plusieurs lectures.** Le code actuel ouvre une connexion et
  s'authentifie à chaque registre lu.
- **Une écriture n'est jamais répétée automatiquement.**
- **L'auteur d'origine sera avisé si les essais sont concluants.**

## Étapes

- [x] Client asynchrone et faux GT125 pour les tests
- [ ] Essais sur un vrai GT125 (voir plus bas)
- [ ] Configuration dans l'interface et import de la configuration existante
- [ ] Thermostats, lumières et contrôleurs de charge sur le nouveau client
- [ ] Migration, un appareil à la fois
- [ ] Horaires, sauvegarde et restauration, notifications en temps réel

L'intégration existante n'utilise pas encore le nouveau client.

## Essais sur le vrai GT125

Python 3.11 ou plus, sur un ordinateur du même réseau. Rien à installer. Ces
commandes ne modifient aucun réglage de thermostat.

```sh
python3 tools/gt125_test.py ping ADRESSE_IP
python3 tools/gt125_test.py jumeler ADRESSE_IP
python3 tools/gt125_test.py identifier
python3 tools/gt125_test.py mesurer
```

La clé API est gardée dans `~/.gt125.json`, hors du dépôt. Elle donne accès au
chauffage : ne pas la publier.

Questions auxquelles ces essais doivent répondre :

1. Neviweb continue-t-il de fonctionner après le jumelage local?
2. Le GT125 accepte-t-il plusieurs lectures dans une même session?
3. Combien de temps prend une lecture?

## Tests

```sh
python3 -m unittest discover -s tests
```

Le faux GT125 reproduit ce que le code existant suppose du protocole. Il ne
prouve pas le comportement du vrai.
