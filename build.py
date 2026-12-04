"""Étape 2 : classe les revues et produit la liste des revues hybrides.

Entrées : data/counts.csv, data/sources.jsonl (produits par fetch.py), config/overrides.csv
Sorties : output/revues_hybrides.csv / .xlsx (liste finale)
          output/revues_a_verifier.csv (revues fermées selon OpenAlex mais avec un APC listé)
          output/revues_candidates_toutes.csv (toutes les revues examinées, avec le motif)
          output/editeurs_evolution_hybride_2025_2026.csv (diagnostic des chutes d'hybrides)
"""
import json
from collections import defaultdict
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
DATA, OUT = ROOT / "data", ROOT / "output"

# ---- Seuils ----------------------------------------------------------------
MIN_ARTICLES_2026 = 20  # revues avec moins d'articles en 2026 : écartées (trop peu pour conclure)
# Part d'articles en accès ouvert chez l'éditeur (hybrid + bronze + gold + diamond) au-delà de
# laquelle une revue non-DOAJ est considérée comme full-OA mal étiquetée par OpenAlex.
# Le bronze est inclus : c'est ainsi qu'apparaissent les revues full-OA dont la licence n'est pas
# détectée. La part retenue est le minimum entre la part calculée sur tous les articles et celle
# calculée sur les articles avec références (cf. MIN_REF_ARTICLES), pour ne pas exclure à tort
# une revue hybride dont les suppléments de résumés de congrès sont en accès libre.
MAX_OA_SHARE = 0.85
MIN_REF_ARTICLES = 20   # nb minimal d'articles avec références pour calculer la part OA sur ce sous-ensemble
MIN_HYBRID_2026 = 2     # nb minimal d'articles hybrides 2026 pour être "hybride" sur 2026
# Revues sans (ou quasi sans) hybride en 2026 : on regarde 2023-2025 (blocage de bot, retard de détection)
RECENT_YEARS = [2023, 2024, 2025]
MIN_HYBRID_RECENT = 3   # nb minimal d'hybrides cumulés 2023-2025
# Discipline = champ OpenAlex (primary_topic.field) dominant parmi les articles 2024-2026 de la
# revue ; "Multidisciplinaire" si ce champ pèse moins de 30 % des articles.
MULTIDISCIPLINARY_SHARE = 0.30
# Diagnostic : éditeur dont la part d'hybrides 2026 tombe sous 25 % de celle de 2025
PUBLISHER_DROP_RATIO = 0.25
# Alerte "suppléments" : moins de 50 % d'articles avec références alors que l'éditeur en a >= 80 %
SUPPLEMENT_REF_SHARE, SUPPLEMENT_PUBLISHER_REF_SHARE = 0.5, 0.8


def topic_profile(topics):
    """Depuis les topics de la fiche revue (tout l'historique) : champ dominant, sous-champ
    principal de chaque champ, et correspondance champ -> domaine."""
    by_field, sub, dom = defaultdict(int), {}, {}
    for t in topics or []:
        f = t["field"]["display_name"]
        by_field[f] += t["count"]
        sub.setdefault(f, t["subfield"]["display_name"])
        dom[f] = t["domain"]["display_name"]
    top = max(by_field, key=by_field.get) if by_field else None
    return top, sub, dom


def recent_disciplines():
    """Champ dominant parmi les articles 2024-2026 de chaque revue (data/fields.csv)."""
    f = pd.read_csv(DATA / "fields.csv", index_col="source_id")
    tot = f.sum(axis=1)
    return pd.DataFrame({"champ": f.idxmax(axis=1), "part_champ": (f.max(axis=1) / tot).round(3)})


def load():
    counts = pd.read_csv(DATA / "counts.csv", index_col="source_id")
    recent = recent_disciplines()
    rows, field_domain = [], {}
    with open(DATA / "sources.jsonl") as f:
        for line in f:
            s = json.loads(line)
            sid = s["id"].rsplit("/", 1)[-1]
            top_hist, sub, dom = topic_profile(s.get("topics"))
            field_domain.update(dom)
            if sid in recent.index:
                field, share = recent.at[sid, "champ"], recent.at[sid, "part_champ"]
            else:
                field, share = top_hist, None
            multi = share is not None and share < MULTIDISCIPLINARY_SHARE
            rows.append({
                "source_id": sid,
                "revue": s["display_name"],
                "issn_l": s.get("issn_l"),
                "issn": ";".join(s.get("issn") or []),
                "editeur": s.get("host_organization_name"),
                "pays_editeur": s.get("country_code"),
                "discipline": "Multidisciplinaire" if multi else field,
                "champ_principal": field,
                "part_champ_principal": share,
                "sous_discipline": None if multi else sub.get(field),
                "is_oa": s.get("is_oa"),
                "is_in_doaj": s.get("is_in_doaj"),
                "oa_flip_year": s.get("oa_flip_year"),
                "apc_usd": s.get("apc_usd"),
                "type": s.get("type"),
            })
    meta = pd.DataFrame(rows).set_index("source_id")
    meta["domaine"] = meta["champ_principal"].map(field_domain)
    meta.loc[meta.discipline == "Multidisciplinaire", "domaine"] = "Multidisciplinaire"
    return meta.join(counts, how="inner")


def _share(num, den):
    return (num / den.where(den > 0)).round(3)


def _oa(df, p, y):
    return df[f"{p}_hybrid_{y}"] + df[f"{p}_bronze_{y}"] + df[f"{p}_golddiamond_{y}"]


def add_shares(df):
    for p in ("n", "r"):
        for s in ("all", "hybrid", "bronze", "golddiamond"):
            df[f"{p}_{s}_recent"] = df[[f"{p}_{s}_{y}" for y in RECENT_YEARS]].sum(axis=1)
    for y in RECENT_YEARS + [2026, "recent"]:
        df[f"part_hybride_{y}"] = _share(df[f"n_hybrid_{y}"], df[f"n_all_{y}"])
        part_n = _share(_oa(df, "n", y), df[f"n_all_{y}"])
        part_r = _share(_oa(df, "r", y), df[f"r_all_{y}"]).where(df[f"r_all_{y}"] >= MIN_REF_ARTICLES)
        df[f"part_oa_tous_{y}"], df[f"part_oa_refs_{y}"] = part_n, part_r
        df[f"part_oa_{y}"] = pd.concat([part_n, part_r], axis=1).min(axis=1)
    df["part_avec_refs_2026"] = _share(df["r_all_2026"], df["n_all_2026"])
    return df


def supplement_alert(df):
    pub = df.groupby("editeur")[["r_all_2026", "n_all_2026"]].sum()
    pub_ref = (pub.r_all_2026 / pub.n_all_2026).rename("pub_ref")
    pr = df["editeur"].map(pub_ref)
    flag = (df.part_avec_refs_2026 < SUPPLEMENT_REF_SHARE) & (pr >= SUPPLEMENT_PUBLISHER_REF_SHARE)
    return flag.map({True: "articles sans références nombreux (suppléments de résumés probables) : "
                           "préférer les colonnes *_avec_refs", False: ""})


def publisher_drop(df):
    """Éditeurs dont la part d'hybrides chute fortement en 2026 vs 2025 (blocage ? passage full OA ?)."""
    g = df.groupby("editeur")[["n_hybrid_2025", "n_all_2025", "n_hybrid_2026", "n_all_2026"]].sum()
    g = g[(g.n_hybrid_2025 >= 50) & (g.n_all_2026 >= 200)]
    g["part_2025"] = g.n_hybrid_2025 / g.n_all_2025
    g["part_2026"] = g.n_hybrid_2026 / g.n_all_2026
    g["ratio"] = g.part_2026 / g.part_2025
    return g.sort_values("ratio")


def load_overrides():
    """config/overrides.csv : corrections manuelles (cle = editeur | source_id | issn_l)."""
    f = ROOT / "config" / "overrides.csv"
    if not f.exists():
        return {}
    o = pd.read_csv(f, comment="#")
    return {(r.cle, r.valeur): (r.statut, r.motif) for r in o.itertuples()}


def classify_one(sid, r, overrides, suspicious):
    for k in (("source_id", sid), ("issn_l", r["issn_l"]), ("editeur", r["editeur"])):
        if k in overrides:
            return overrides[k][0], f"correction manuelle : {overrides[k][1]}"
    if r["type"] != "journal":
        return "exclu", "pas une revue"
    if r["is_in_doaj"] or r["is_oa"]:
        return "exclu", "full OA (DOAJ / is_oa OpenAlex)"
    if pd.notna(r["oa_flip_year"]) and r["oa_flip_year"] <= 2026:
        return "exclu", f"passée full OA en {int(r['oa_flip_year'])}"
    if r["n_all_2026"] < MIN_ARTICLES_2026:
        return "exclu", f"< {MIN_ARTICLES_2026} articles en 2026"
    if r["part_oa_2026"] > MAX_OA_SHARE:
        return "exclu", f"part OA 2026 > {MAX_OA_SHARE:.0%} : full OA probable"
    if r["n_hybrid_2026"] >= MIN_HYBRID_2026:
        return "hybride", "hybrides en 2026"
    # Peu ou pas d'hybride vu en 2026 : regarder les années récentes
    if r["n_hybrid_recent"] >= MIN_HYBRID_RECENT and (r["part_oa_recent"] or 0) <= MAX_OA_SHARE:
        tag = " ; éditeur en forte baisse d'hybrides en 2026" if r["editeur"] in suspicious else ""
        return ("hybride (historique)",
                f"{int(r['n_hybrid_2026'])} hybride(s) en 2026 mais {int(r['n_hybrid_recent'])} en 2023-2025{tag}")
    if pd.notna(r["apc_usd"]):
        return ("à vérifier", "aucun / trop peu d'hybrides observés (2023-2026) mais APC listé par "
                              "OpenAlex : option OA possible, ou blocage de la détection")
    return "exclu", "aucun / trop peu d'hybrides (2023-2026) : revue fermée"


COLUMNS = {  # colonne interne -> colonne de sortie
    "revue": "revue", "issn_l": "issn_l", "issn": "issn", "discipline": "discipline",
    "n_all_2026": "nb_articles_2026", "n_all_2026_fr": "nb_articles_2026_FR",
    "r_all_2026": "nb_articles_2026_avec_refs", "r_all_2026_fr": "nb_articles_2026_FR_avec_refs",
    "statut": "statut", "alerte": "alerte",
    "n_hybrid_2026": "nb_hybrides_2026", "part_hybride_2026": "part_hybride_2026",
    "n_hybrid_2026_fr": "nb_hybrides_2026_FR",
    "n_hybrid_recent": "nb_hybrides_2023_2025", "part_hybride_recent": "part_hybride_2023_2025",
    "part_oa_2026": "part_oa_2026",
    "sous_discipline": "sous_discipline", "domaine": "domaine",
    "champ_principal": "champ_principal", "part_champ_principal": "part_champ_principal",
    "editeur": "editeur",
    "pays_editeur": "pays_editeur", "apc_usd": "apc_usd", "motif": "motif",
}


def main():
    OUT.mkdir(exist_ok=True)
    df = add_shares(load())
    drops = publisher_drop(df)
    drops.to_csv(OUT / "editeurs_evolution_hybride_2025_2026.csv")
    suspicious = set(drops.index[drops.ratio < PUBLISHER_DROP_RATIO])
    overrides = load_overrides()
    df[["statut", "motif"]] = [classify_one(sid, r, overrides, suspicious) for sid, r in df.iterrows()]
    df["alerte"] = supplement_alert(df)

    out_all = df.reset_index()
    extra = [c for c in out_all.columns if c.startswith(("n_", "r_", "part_")) and c not in COLUMNS]
    out_all[["source_id"] + list(COLUMNS) + extra].rename(columns=COLUMNS) \
        .sort_values(["statut", "nb_articles_2026"], ascending=[False, False]) \
        .to_csv(OUT / "revues_candidates_toutes.csv", index=False)

    final = (out_all[out_all.statut.str.startswith("hybride")]
             .sort_values(["n_all_2026_fr", "n_all_2026"], ascending=False)
             [list(COLUMNS) + ["source_id"]].rename(columns=COLUMNS))
    final.to_csv(OUT / "revues_hybrides.csv", index=False)
    final.to_excel(OUT / "revues_hybrides.xlsx", index=False, freeze_panes=(1, 1))

    (out_all[out_all.statut == "à vérifier"].sort_values("n_all_2026_fr", ascending=False)
     [list(COLUMNS) + ["source_id"]].rename(columns=COLUMNS)
     .to_csv(OUT / "revues_a_verifier.csv", index=False))

    print(df.statut.value_counts().to_string())
    print("\nMotifs d'exclusion :")
    print(df[df.statut == "exclu"].motif.str.replace(r"en \d{4}$", "", regex=True)
          .value_counts().head(15).to_string())
    print(f"\nÉditeurs en forte baisse d'hybrides 2026 : {sorted(suspicious)}")
    print(f"\nListe finale : {len(final)} revues, {final.nb_articles_2026.sum()} articles 2026 "
          f"({final.nb_articles_2026_avec_refs.sum()} avec refs), {final.nb_articles_2026_FR.sum()} "
          f"articles 2026 FR ({final.nb_articles_2026_FR_avec_refs.sum()} avec refs), "
          f"{(final.alerte != '').sum()} revues avec alerte suppléments")


if __name__ == "__main__":
    main()
