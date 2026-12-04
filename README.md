# Revues hybrides (OpenAlex)

Liste des revues hybrides actives en 2026 d'après OpenAlex. Pour chaque revue : nom, ISSN,
discipline, nombre d'articles 2026 et nombre d'articles 2026 avec au moins une affiliation française.

## Lancer

```bash
echo "OPENALEX_API_KEY=..." > .env   # jamais commité (.gitignore)
python3 fetch.py   # ~15 min la première fois, ~1 à 1,5 $ de crédits OpenAlex ; réponses mises en cache dans cache/
python3 build.py   # classification + fichiers de sortie, quelques secondes
```

Pour rafraîchir les données, supprimer `cache/` avant de relancer `fetch.py`.
Les seuils sont des constantes en tête de `build.py` : on peut les modifier et relancer `build.py` seul.

## Sorties (`output/`)

| Fichier | Contenu |
|---|---|
| `revues_hybrides.csv` / `.xlsx` | la liste finale, triée par nombre d'articles FR 2026 |
| `revues_a_verifier.csv` | revues sans hybride observé mais avec un APC listé par OpenAlex |
| `revues_candidates_toutes.csv` | toutes les revues examinées, avec statut et motif (non commité, ~30 Mo) |
| `editeurs_evolution_hybride_2025_2026.csv` | diagnostic : part d'hybrides 2025 vs 2026 par éditeur |

Colonnes principales : `revue`, `issn_l`, `issn`, `discipline`, `nb_articles_2026`,
`nb_articles_2026_FR`, puis `statut`, `alerte`, les comptes et parts d'hybrides, `editeur`, `source_id` OpenAlex.

## Méthode

**Articles** : œuvres OpenAlex de type `article` ou `review`, dont la source principale est une revue.
**FR** : au moins un auteur affilié à une institution française (`authorships.institutions.country_code:FR`).
Les articles sans affiliation renseignée ne sont pas comptés en FR.

Les comptes viennent de requêtes `group_by=primary_location.source.id` (toutes les revues d'un
coup), pour 2023 à 2026 et par statut OA (`hybrid`, `bronze`, `gold|diamond`).

**Classification** (dans l'ordre, la première règle qui s'applique décide) :

1. `config/overrides.csv` : corrections manuelles (par éditeur, `source_id` ou ISSN-L).
2. Full OA selon OpenAlex (`is_in_doaj`, `is_oa`, ou `oa_flip_year` ≤ 2026) : exclue.
3. Moins de **20 articles** en 2026 : exclue.
4. Part OA 2026 > **85 %** : full OA probable, exclue. La part OA = (hybrid + bronze + gold +
   diamond) / total. Le bronze compte parce que les revues full-OA dont la licence n'est pas
   détectée apparaissent en bronze. La part retenue est le *minimum* de deux calculs : sur tous les
   articles, et sur les articles avec au moins une référence (si ≥ 20 articles). Le second calcul
   évite d'exclure une revue hybride dont les suppléments de résumés de congrès sont en accès libre.
5. Au moins **2 articles hybrides** en 2026 : `hybride`.
6. Sinon, au moins **3 hybrides en 2023-2025** et part OA récente ≤ 85 % : `hybride (historique)`.
   Ce cas couvre une détection 2026 bloquée (bot) ou en retard.
7. Sinon, si OpenAlex liste un APC pour la revue : `à vérifier`. Sinon : revue fermée, exclue.

**Discipline** : champ OpenAlex (`primary_topic.field`) le plus fréquent parmi les articles
2024-2026 de la revue. Si ce champ fait moins de 30 % des articles, la discipline est
« Multidisciplinaire » (Nature, Science…). `champ_principal` garde le champ majoritaire.

## Limites connues

- **Suppléments de résumés de congrès** : OpenAlex les type souvent `article`. Annals of Oncology
  compte ainsi 4 959 « articles » en 2026, dont 154 avec références. Le comptage n'est pas corrigé
  automatiquement. La colonne `alerte` signale ces cas (moins de 50 % d'articles avec références
  chez un éditeur qui en a au moins 80 %). Pour ces revues, préférer `nb_articles_2026_avec_refs`
  et `nb_articles_2026_FR_avec_refs`. Ces colonnes ne servent pas de comptage par défaut : OpenAlex
  extrait des références du texte intégral des articles OA, donc le filtre « avec références »
  favorise l'OA et retire de vrais articles chez les éditeurs qui ne déposent pas leurs références
  (Inderscience par exemple).
- **Seuil de 85 %** : des hybrides réels à très forte adoption de l'OA via les accords
  transformants dépassent ce seuil (une centaine de revues des grands éditeurs entre 85 et 98 %, par
  exemple Antiquity). Au-dessus de 98 %, ce sont surtout des revues full-OA récentes, pas encore
  dans le DOAJ.
- **Full-OA mal détectées** : les revues dont OpenAlex ne voit qu'une partie de l'OA échappent au
  seuil (par exemple Hans Publishers, corrigé dans `overrides.csv`). Pour d'autres petits éditeurs,
  à ajouter au fil de l'eau.
- **Blocages permanents** : une revue dont l'OA n'a jamais été détecté en 2023-2026 reste « fermée ».
  Le statut `à vérifier` (APC listé) en récupère une partie.
- Les ruptures 2025→2026 par éditeur relèvent souvent d'un passage au full OA, pas d'un blocage :
  la Royal Society a basculé ses revues en 2026.
