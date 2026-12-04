"""Étape 1 : télécharge depuis OpenAlex les comptages par revue et les métadonnées des revues.

Sortie : data/counts.csv (une ligne par revue OpenAlex, une colonne par comptage)
         data/fields.csv (articles 2024-2026 par revue et par champ disciplinaire)
         data/sources.jsonl (métadonnées des revues candidates)
"""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

from openalex_client import get, group_by_all

DATA = Path(__file__).resolve().parent / "data"
YEARS = [2023, 2024, 2025, 2026]
# "Articles" = types OpenAlex article + review (hors éditoriaux, errata, comptes rendus...).
BASE = "type:article|review,primary_location.source.type:journal"
# Sous-ensemble avec au moins une référence bibliographique : écarte les résumés de congrès
# publiés en supplément (typés "article" par OpenAlex). Utilisé seulement en complément :
# il est biaisé vers l'OA (OpenAlex extrait des références du texte intégral des articles OA).
REF = "referenced_works_count:>0"
FR = "authorships.institutions.country_code:FR"
STATUSES = {
    "all": None,
    "hybrid": "open_access.oa_status:hybrid",
    "bronze": "open_access.oa_status:bronze",
    "golddiamond": "open_access.oa_status:gold|diamond",
}
# Les métadonnées ne sont récupérées que pour les revues ayant au moins ce nombre
# d'articles en 2026 (le seuil final, plus strict, est appliqué dans build.py).
MIN_FETCH_2026 = 10


def queries():
    """n_* : tous les articles ; r_* : articles avec au moins une référence."""
    q = {}
    for prefix, base in (("n", BASE), ("r", f"{BASE},{REF}")):
        for y in YEARS:
            for s, f in STATUSES.items():
                q[f"{prefix}_{s}_{y}"] = ",".join(x for x in (f"publication_year:{y}", base, f) if x)
        q[f"{prefix}_all_2026_fr"] = f"publication_year:2026,{base},{FR}"
        q[f"{prefix}_hybrid_2026_fr"] = f"publication_year:2026,{base},{FR},{STATUSES['hybrid']}"
    return q


def fetch_counts():
    q = queries()
    with ThreadPoolExecutor(max_workers=6) as ex:
        results = dict(zip(q, ex.map(group_by_all, q.values())))
    for name, res in results.items():
        print(f"{name}: {len(res)} revues, {sum(res.values())} articles")
    df = pd.DataFrame(results).fillna(0).astype(int)
    df.index = df.index.str.replace("https://openalex.org/", "", regex=False)
    df.index.name = "source_id"
    df = df[df.index.str.startswith("S")]  # retire la clé "unknown"
    return df


FIELD_YEARS = "2024-2026"


def fetch_fields():
    """Nb d'articles 2024-2026 par revue et par champ OpenAlex (primary_topic.field) : sert à
    déterminer la discipline sur la production récente plutôt que sur tout l'historique."""
    d = get("works", {"filter": f"publication_year:{FIELD_YEARS},{BASE}",
                      "group_by": "primary_topic.field.id"})
    fields = {g["key"].rsplit("/", 1)[-1]: g["key_display_name"] for g in d["group_by"]}
    q = {name: f"publication_year:{FIELD_YEARS},{BASE},primary_topic.field.id:{fid}"
         for fid, name in fields.items()}
    with ThreadPoolExecutor(max_workers=6) as ex:
        results = dict(zip(q, ex.map(group_by_all, q.values())))
    df = pd.DataFrame(results).fillna(0).astype(int)
    df.index = df.index.str.replace("https://openalex.org/", "", regex=False)
    df.index.name = "source_id"
    return df[df.index.str.startswith("S")]


SOURCE_FIELDS = ",".join([
    "id", "display_name", "issn_l", "issn", "type", "host_organization_name",
    "host_organization_lineage", "country_code", "is_oa", "is_in_doaj", "is_in_doaj_since_year",
    "is_high_oa_rate", "oa_flip_year", "is_ojs", "is_in_scielo", "is_core", "apc_usd", "topics", "first_publication_year",
    "last_publication_year", "works_count",
])


def fetch_sources(ids):
    batches = [ids[i:i + 100] for i in range(0, len(ids), 100)]

    def one(batch):
        d = get("sources", {"filter": "openalex:" + "|".join(batch),
                            "per_page": 100, "select": SOURCE_FIELDS})
        return d["results"]

    with ThreadPoolExecutor(max_workers=6) as ex:
        sources = [r for res in ex.map(one, batches) for r in res]
    for s in sources:  # topics allégés (le fichier complet ferait ~700 Mo)
        s["topics"] = [{"count": t["count"],
                        "field": {"display_name": t["field"]["display_name"]},
                        "subfield": {"display_name": t["subfield"]["display_name"]},
                        "domain": {"display_name": t["domain"]["display_name"]}}
                       for t in s.get("topics") or []]
    return sources


def main():
    DATA.mkdir(exist_ok=True)
    counts = fetch_counts()
    counts.to_csv(DATA / "counts.csv")
    fields = fetch_fields()
    fields.to_csv(DATA / "fields.csv")
    print(f"Disciplines : {len(fields)} revues x {fields.shape[1]} champs")
    ids = sorted(counts.index[counts["n_all_2026"] >= MIN_FETCH_2026])
    print(f"{len(ids)} revues avec >= {MIN_FETCH_2026} articles en 2026 : récupération des métadonnées")
    sources = fetch_sources(ids)
    with open(DATA / "sources.jsonl", "w") as f:
        for s in sources:
            f.write(json.dumps(s, ensure_ascii=False) + "\n")
    print(f"{len(sources)} fiches revues écrites")


if __name__ == "__main__":
    main()
