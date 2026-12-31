# Sinopé GT125 pour Home Assistant

Contrôle local des appareils Sinopé de première génération (Mi-Wi) par une
passerelle GT125 : sans script, sans YAML, et avec Neviweb seulement si on le veut.
[English version](../README.md)

**La version 2 est une réécriture en bêta.** Elle a été testée avec un vrai GT125 et des
thermostats Ouellet OTH3600-GA-GT. Les autres appareils, et l'import de Neviweb, ont
seulement été testés avec des simulations. Le projet d'origine est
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

Les horaires et les températures de plancher viennent de Neviweb : voir plus bas.

## En provenance de l'intégration Neviweb

Pour ceux qui utilisent [claudegel/sinope-1](https://github.com/claudegel/sinope-1)
(`neviweb:` dans `configuration.yaml`) avec un GT125. Le GT130 n'est pas pris en charge.

1. Faire une sauvegarde complète de Home Assistant : la dernière étape est sans retour.
2. Installer cette intégration à côté de l'autre et jumeler le GT125, comme plus haut.
   L'application et le site Neviweb continuent de fonctionner.
3. Sur la page de l'intégration, choisir *Importer de Neviweb*. Tous les appareils de ce
   GT125 sont ajoutés avec leur nom et leur puissance, sans appuyer sur aucun bouton.
   Laisser *Rester connecté à Neviweb* coché pour garder toutes les fonctions de l'autre
   intégration.
4. Comparer les deux un certain temps au besoin, puis retirer le bloc `neviweb:` et
   redémarrer.
5. Dans *Paramètres > Réparations*, accepter de reprendre les entités. Elles gardent leur
   ID, donc leur historique. Pour garder plutôt les nouvelles entités, ignorer l'avis.

Les actions `neviweb.*` et le préréglage `eco` sont remplacés par des réglages sur la page
de chaque appareil. Les automatisations qui les utilisent sont à modifier.

## Avec Neviweb

*Rester connecté à Neviweb*, dans l'import, ajoute ce que le GT125 ne donne pas localement.
Le courriel et le mot de passe sont alors enregistrés dans Home Assistant. Le contrôle des
appareils reste local : il continue si Neviweb est en panne.

- **Thermostat de plancher :** température du plancher, contrôle selon le plancher ou l'air
  ambiant, limites de consigne, limites de température du plancher et de l'air, chauffage
  auxiliaire, type de sonde.
- **Thermostat basse tension :** la même chose, avec la durée des cycles principal et
  auxiliaire et la protection de la pompe.
- **Thermostat mural, contrôleur de charge :** Éco Sinopé.
- **Interrupteur, gradateur :** puissance raccordée, couleur et intensité des voyants,
  comportement en mode absence.
- **Tous :** énergie de l'heure et du jour, pour le tableau de bord *Énergie*, et signal.
- **GT125 :** mode présence ou absence de toute la maison.

**Horaire d'un thermostat :** *Configurer* sur la page de l'intégration, puis *Horaire d'un
thermostat*. Choisir un jour, changer ses périodes, en ajouter, le copier vers d'autres
jours. Neviweb n'offre pas de supprimer une période.

Neviweb est lu toutes les 5 minutes, et l'énergie toutes les 30 minutes. Pour arrêter,
choisir *Configurer*, puis *Se déconnecter de Neviweb*.

## Mises à jour

Home Assistant affiche les notes de chaque version, tirées de
[CHANGELOG.md](../CHANGELOG.md). Pour recevoir les bêtas, activer l'interrupteur
*Pre-release* de ce dépôt dans HACS.

## Partager un problème

Utiliser *Télécharger les diagnostics* sur la page de l'intégration. Le fichier ne
contient ni la clé API, ni l'ID de la passerelle, ni son adresse.
