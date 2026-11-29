# Règles du planning 2027

## Fichier des personnes

Le fichier `people.csv` utilise les colonnes suivantes :

- `name` : nom de la personne ;
- `competence jour` : compétence utilisée pour les jours de semaine ;
- `competence week end` : compétences utilisées pour les gardes du dimanche et des jours fériés nationaux ;
- `temps partiel` : colonne facultative indiquant le repos hebdomadaire.

Les compétences acceptées sont `equine`, `canine` et `rurale`. Plusieurs compétences peuvent être séparées par des points-virgules. Les compétences de semaine et celles du week-end peuvent être différentes. Les anciens en-têtes du fichier CSV restent acceptés.

La colonne `temps partiel` accepte un jour français du lundi au samedi :

- jour seul : repos complet hebdomadaire, taux de 80 % ;
- jour suivi de `matin` ou `après-midi` : repos d’une demi-journée, taux de 90 % ;
- valeur vide ou colonne absente : aucun repos hebdomadaire, taux de 100 %.

Une demi-journée de repos compte pour 0,5 jour travaillé. Un changement ponctuel dans la chronologie remplace le repos hebdomadaire pour la date sélectionnée, sans modifier le taux annuel.

## Jours non travaillés dans la chronologie

Chaque date peut être basculée individuellement entre non travaillée (`NT`) et travaillée. Lorsqu’une personne a les cinq dates du lundi au vendredi de la même semaine explicitement marquées `NT`, les samedis et dimanches du week-end précédent et du week-end suivant sont aussi marqués `NT`. Ces changements restent en place si un jour de semaine est ensuite rétabli comme travaillé ; il faut modifier manuellement les dates du week-end pour les rétablir. Un changement efface le planning des gardes déjà généré afin qu’il puisse être recalculé. Une modification des personnes ou compétences dans `people.csv` invalide également le planning enregistré.

Les jours fériés nationaux sont planifiés comme les dimanches, avec les compétences de week-end. Ils ne sont pas ajoutés au compteur du lundi au samedi.

## Gardes du dimanche et compteurs

Chaque dimanche et jour férié national est attribué à exactement deux personnes. Leurs compétences combinées de la colonne `competence week end` doivent couvrir équin, canin et rural. Un jour férié qui tombe un dimanche partage la même affectation : il n’y a qu’une garde à cette date. Chaque personne affectée compte une garde et une journée travaillée. La génération remplace les jours fériés marqués manuellement comme travaillés. Une modification de date rend le planning existant obsolète ; il faut le générer à nouveau. Un clic ne crée jamais une garde manuelle.

Les trois compteurs annuels sont :

1. jours travaillés du lundi au samedi, hors jours fériés nationaux, congés et repos hebdomadaire ; un repos ponctuel rétabli comme travaillé compte un jour ;
2. gardes attribuées le dimanche et les jours fériés ;
3. dimanches et jours fériés nationaux attribués ou marqués comme travaillés.

Un dimanche qui est aussi un jour férié n’est compté qu’une fois dans le troisième compteur.
