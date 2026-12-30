# Sinopé GT125 pour Home Assistant

Contrôle local des appareils Sinopé de première génération (Mi-Wi) par une
passerelle GT125 : sans infonuagique, sans script et sans YAML.
[English version](../README.md)

**La version 2 est une réécriture en bêta.** Elle a été testée avec une passerelle
simulée, pas encore avec une vraie. Le projet d'origine est
[claudegel/sinope-gt125](https://github.com/claudegel/sinope-gt125).

## Prérequis

- Home Assistant 2026.10 ou plus récent
- Un GT125 sur le même réseau que Home Assistant

## Installation

1. Dans HACS, ajouter `https://github.com/poupouproject/sinope-gt125` comme dépôt
   personnalisé de type *Intégration*, puis le télécharger.
2. Redémarrer Home Assistant.
3. Dans *Paramètres > Appareils et services > Ajouter une intégration*, choisir
   *Sinopé GT125*. L'adresse est déjà remplie si la passerelle est trouvée.
4. Entrer l'ID inscrit au dos du GT125, valider, puis appuyer sur son bouton WEB.
5. Sur la page de l'intégration, choisir *Ajouter un appareil*, appuyer sur les
   deux boutons du thermostat et le nommer. Répéter pour chaque appareil.

## Sur la page de chaque appareil

Un réglage apparaît quand l'appareil a répondu, habituellement en quelques minutes.

- **Thermostat :** consigne, mode, absence, consignes minimale, maximale et
  d'absence, préchauffage anticipé, verrouillage, rétroéclairage, deuxième affichage,
  unité, format de l'heure, intensité du chauffage et puissance raccordée.
- **Interrupteur, gradateur :** marche/arrêt, intensité, verrouillage, minuterie.
- **Contrôleur de charge :** marche/arrêt, puissance, puissance raccordée,
  verrouillage, minuterie.

Pour voir la température extérieure sur les thermostats, choisir sa source avec
*Configurer* sur la page de l'intégration, puis régler le deuxième affichage.

## Remplacer un thermostat brisé

Les réglages sont sauvegardés à mesure qu'ils sont lus. Dans le menu de l'appareil,
choisir *Remplacer l'appareil* : le nouveau thermostat reçoit les réglages sauvegardés
et garde les mêmes entités. L'horaire n'est pas inclus.

## En provenance de la version 1

Le bloc `sinope:` de `configuration.yaml` ne sert plus : le retirer et ajouter les
appareils à nouveau. La couleur des DEL et le mode avancé de rétroéclairage ne sont pas
encore revenus. Les horaires et les températures de plancher ne sont pas offerts : leurs
registres sont inconnus.

## Partager un problème

Utiliser *Télécharger les diagnostics* sur la page de l'intégration. Le fichier ne
contient ni la clé API, ni l'ID de la passerelle, ni son adresse.
