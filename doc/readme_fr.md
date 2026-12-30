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

## Appareils

Thermostats, interrupteurs, gradateurs et contrôleurs de charge.

## En provenance de la version 1

Le bloc `sinope:` de `configuration.yaml` ne sert plus : le retirer et ajouter les
appareils à nouveau. Ces fonctions de la version 1 ne sont pas encore revenues :
verrouillage du clavier, rétroéclairage, deuxième affichage, température
extérieure, couleur des DEL, minuteries, limites de consigne et mesure de puissance.

## Partager un problème

Utiliser *Télécharger les diagnostics* sur la page de l'intégration. Le fichier ne
contient ni la clé API, ni l'ID de la passerelle, ni son adresse.
