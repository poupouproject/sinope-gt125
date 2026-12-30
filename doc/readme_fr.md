# Sinopé GT125 pour Home Assistant

Contrôle local des appareils Sinopé de première génération (Mi-Wi) par une
passerelle GT125 : sans infonuagique, sans script et sans YAML.
[English version](../README.md)

**La version 2 est une réécriture en bêta.** Elle a été testée avec une passerelle
simulée, pas encore avec une vraie. Le projet d'origine est
[claudegel/sinope-gt125](https://github.com/claudegel/sinope-gt125).

## Prérequis

- Home Assistant 2026.11 ou plus récent
- Un GT125 sur le même réseau que Home Assistant

## Installation

1. Dans HACS, ajouter `https://github.com/poupouproject/sinope-gt125` comme dépôt
   personnalisé de type *Intégration*, puis le télécharger.
2. Redémarrer Home Assistant.
3. Dans *Paramètres > Appareils et services > Ajouter une intégration*, choisir
   *Sinopé GT125*. L'adresse est déjà remplie si la passerelle est trouvée.
4. Entrer l'ID inscrit au dos du GT125, valider, puis appuyer sur son bouton WEB.
5. Sur la page de l'intégration, choisir *Ajouter un appareil*, appuyer sur les
   deux boutons du thermostat et le nommer. Répéter pour chaque appareil. Un
   thermostat est reconnu, et sa température aide à savoir lequel c'est.

## Sur la page de chaque appareil

Un réglage apparaît quand l'appareil a répondu, habituellement en quelques minutes.

- **Thermostat :** consigne, mode, absence, consignes minimale, maximale et
  d'absence, préchauffage anticipé, verrouillage, rétroéclairage, deuxième affichage,
  unité, format de l'heure, intensité du chauffage et puissance raccordée.
  Certains, comme le Ouellet OTH3600-GA-GT, ne connaissent pas leur puissance : l'entrer
  dans *Puissance raccordée à utiliser* pour obtenir la *Puissance estimée*. Pour
  l'énergie en kWh, ajouter l'entrée *Intégrale* de Home Assistant sur ce capteur.
- **Interrupteur, gradateur :** marche/arrêt, intensité, verrouillage, minuterie.
- **Contrôleur de charge :** marche/arrêt, puissance, puissance raccordée,
  verrouillage, minuterie.

Pour voir la température extérieure sur les thermostats, choisir sa source avec
*Configurer* sur la page de l'intégration, puis régler le deuxième affichage.

## Remplacer un appareil brisé

Les réglages sont sauvegardés à mesure qu'ils sont lus. Dans le menu de l'appareil,
choisir *Remplacer l'appareil* : le nouvel appareil reçoit les réglages sauvegardés et
garde les mêmes entités. L'horaire d'un thermostat n'est pas inclus.

## En provenance de la version 1

1. Faire une sauvegarde complète de Home Assistant : elle est nécessaire pour revenir
   à la version 1.
2. Garder le bloc `sinope:` de `configuration.yaml`, installer la version 2 et
   redémarrer. Les passerelles et les appareils sont importés à partir de ce bloc et des
   fichiers `.storage/sinope_devices.json`. Aucun bouton à appuyer.
3. Vérifier les appareils, puis retirer le bloc `sinope:`, comme l'indique l'avis dans
   les réparations.

**Ce qui reste pareil :** les ID des entités, donc l'historique, les automatisations et
les tableaux de bord; les noms donnés dans Home Assistant; les actions `sinope.*`; le
préréglage `temporary`; les attributs comme `heat_level`, `wattage` et `brightness_pct`.

**Ce qui change :**

- Les noms par défaut perdent leur préfixe : « sinope Bureau » devient « Bureau ».
- Ces attributs disparaissent : `alarm`, `rssi`, `server`, `backlight state`,
  `operation_mode`, `led_on` et `led_off`.
- `scan_interval`, `my_city` et `time_zone` sont ignorés. Les appareils sont lus chaque
  minute, et l'emplacement et le fuseau horaire sont ceux de Home Assistant.
- L'heure est envoyée automatiquement aux appareils. Une automatisation qui le fait
  n'est plus nécessaire, mais ne nuit pas.

Les horaires et les températures de plancher ne sont pas offerts : leurs registres sont
inconnus.

## Partager un problème

Utiliser *Télécharger les diagnostics* sur la page de l'intégration. Le fichier ne
contient ni la clé API, ni l'ID de la passerelle, ni son adresse.
