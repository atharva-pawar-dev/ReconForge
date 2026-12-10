"""Candidate primary-key discovery, sampled fast-path ranking (>2M rows), and exact full-data verification."""
from __future__ import annotations

import itertools
from typing import Any, Dict, List, Optional, Sequence, Tuple

import duckdb

from .config import PK_CANDIDATE_POOL, PK_MAX_COMBO, Config
from .models import ConfigurationError, KeyReviewRequiredError, PKCandidate
from .normalize import qident


def _null_key_predicate(cols: Sequence[str], alias: str = "") -> str:
    pfx = f"{alias}." if alias else ""
    return " OR ".join(f"{pfx}{qident(c)} IS NULL" for c in cols)


def _valid_key_predicate(cols: Sequence[str], alias: str = "") -> str:
    pfx = f"{alias}." if alias else ""
    return " AND ".join(f"{pfx}{qident(c)} IS NOT NULL" for c in cols)


def evaluate_key_combination_exact(
    con: duckdb.DuckDBPyConnection,
    src_table: str,
    tgt_table: str,
    cols: Sequence[str],
    na: int,
    nb: int,
    *,
    verified_full_data: bool = True,
    sampled_ranking_used: bool = False,
) -> PKCandidate:
    """Evaluate exact uniqueness, null rates, duplicate rows, and distinct-key overlap on the given relations."""
    grp_sql = ", ".join(qident(c) for c in cols)
    valid_a = _valid_key_predicate(cols)
    null_a = _null_key_predicate(cols)
    join_sql = " AND ".join(f"a.{qident(c)} = b.{qident(c)}" for c in cols)

    nulls_src = int(con.execute(f"SELECT COUNT(*) FROM {qident(src_table)} WHERE {null_a}").fetchone()[0])
    nulls_tgt = int(con.execute(f"SELECT COUNT(*) FROM {qident(tgt_table)} WHERE {null_a}").fetchone()[0])

    valid_rows_src = max(0, na - nulls_src)
    valid_rows_tgt = max(0, nb - nulls_tgt)

    # Extra duplicate occurrences beyond the first occurrence for each valid key
    dups_src = int(con.execute(
        f"SELECT COALESCE(SUM(cnt - 1), 0) FROM ("
        f"SELECT COUNT(*) AS cnt FROM {qident(src_table)} WHERE {valid_a} GROUP BY {grp_sql} HAVING COUNT(*) > 1)"
    ).fetchone()[0])
    dups_tgt = int(con.execute(
        f"SELECT COALESCE(SUM(cnt - 1), 0) FROM ("
        f"SELECT COUNT(*) AS cnt FROM {qident(tgt_table)} WHERE {valid_a} GROUP BY {grp_sql} HAVING COUNT(*) > 1)"
    ).fetchone()[0])

    dist_src = valid_rows_src - dups_src
    dist_tgt = valid_rows_tgt - dups_tgt

    overlap = int(con.execute(
        f"SELECT COUNT(*) FROM ("
        f"(SELECT DISTINCT {grp_sql} FROM {qident(src_table)} WHERE {valid_a}) a "
        f"INNER JOIN (SELECT DISTINCT {grp_sql} FROM {qident(tgt_table)} WHERE {valid_a}) b ON {join_sql})"
    ).fetchone()[0])

    null_rate_src = (nulls_src / na) if na > 0 else 0.0
    null_rate_tgt = (nulls_tgt / nb) if nb > 0 else 0.0
    uniq_rate_src = (dist_src / na) if na > 0 else 1.0
    uniq_rate_tgt = (dist_tgt / nb) if nb > 0 else 1.0

    max_dist = max(dist_src, dist_tgt, 1)
    max_rows = max(na, nb, 1)
    overlap_rate = (overlap / max_rows) if (na > 0 or nb > 0) else 1.0
    distinct_overlap_rate = (overlap / max_dist) if (dist_src > 0 or dist_tgt > 0) else 0.0

    is_unique = (dups_src == 0 and dups_tgt == 0 and nulls_src == 0 and nulls_tgt == 0)

    avg_uniq = 0.5 * (uniq_rate_src + uniq_rate_tgt)
    avg_null = 0.5 * (null_rate_src + null_rate_tgt)
    arity_penalty = 0.015 * (len(cols) - 1)
    score = (0.52 * avg_uniq) + (0.38 * distinct_overlap_rate) - (0.45 * avg_null) - arity_penalty
    if is_unique:
        score += 0.10

    conf = max(0.0, min(0.99, (0.55 * avg_uniq) + (0.45 * distinct_overlap_rate) - (0.50 * avg_null)))
    if is_unique and distinct_overlap_rate >= 0.80:
        conf = max(conf, 0.96)

    if is_unique:
        reason = (
            f"100% unique & non-null across full datasets ({overlap:,} overlapping keys, "
            f"{overlap_rate * 100:.2f}% row match rate)"
            if verified_full_data
            else f"Unique in sample ({overlap:,} overlapping sample keys); requires full-data verification"
        )
    else:
        parts = []
        if dups_src or dups_tgt:
            parts.append(f"dups: src={dups_src:,}, tgt={dups_tgt:,}")
        if nulls_src or nulls_tgt:
            parts.append(f"null keys: src={nulls_src:,}, tgt={nulls_tgt:,}")
        parts.append(f"overlap={overlap:,} ({overlap_rate * 100:.2f}%)")
        reason = "Non-unique key candidate (" + "; ".join(parts) + ")"

    return PKCandidate(
        columns=list(cols),
        arity=len(cols),
        is_unique=is_unique,
        verified_full_data=verified_full_data,
        sampled_ranking_used=sampled_ranking_used,
        uniqueness_rate_src=round(uniq_rate_src, 6),
        uniqueness_rate_tgt=round(uniq_rate_tgt, 6),
        null_rate_src=round(null_rate_src, 6),
        null_rate_tgt=round(null_rate_tgt, 6),
        duplicates_src=dups_src,
        duplicates_tgt=dups_tgt,
        null_keys_src=nulls_src,
        null_keys_tgt=nulls_tgt,
        overlap_count=overlap,
        overlap_rate=round(overlap_rate, 6),
        confidence=round(conf, 4),
        score=round(score, 6),
        reason=reason,
    )


def verify_user_keys(
    con: duckdb.DuckDBPyConnection,
    src_norm: str,
    tgt_norm: str,
    src_headers: Sequence[str],
    tgt_headers: Sequence[str],
    keys: Sequence[str],
    na: int,
    nb: int,
) -> PKCandidate:
    """Validate user-supplied key columns exist on both sides and return full-data key diagnostics."""
    set_a = set(src_headers)
    set_b = set(tgt_headers)
    missing_a = [k for k in keys if k not in set_a]
    missing_b = [k for k in keys if k not in set_b]
    if missing_a or missing_b:
        details = []
        if missing_a:
            details.append(f"missing in Source: {missing_a}")
        if missing_b:
            details.append(f"missing in Target: {missing_b}")
        raise KeyError(f"Primary key column(s) missing from dataset headers ({'; '.join(details)}).")

    return evaluate_key_combination_exact(
        con, src_norm, tgt_norm, keys, na, nb, verified_full_data=True, sampled_ranking_used=False
    )


def discover_primary_keys(
    con: duckdb.DuckDBPyConnection,
    src_norm: str,
    tgt_norm: str,
    common_cols: Sequence[str],
    na: int,
    nb: int,
    cfg: Config,
) -> Tuple[List[str], float, List[PKCandidate]]:
    """
    Discover primary keys with bitmask pruning:
    - Up to `cfg.pk_large_table_threshold` (default 2,000,000 rows): exact evaluation.
    - Above threshold: deterministic modulo sample (up to `cfg.pk_sample_size`, default 1,000,000 rows)
      ranks candidate combinations, followed by mandatory **exact full-data verification** of top candidates!
    - Raises `KeyReviewRequiredError` if no candidate meets minimum reliability criteria when `cfg.require_reliable_pk`.
    """
    if not common_cols:
        raise ConfigurationError(
            "No common non-ignored columns found between Source and Target to evaluate primary keys."
        )

    if na == 0 and nb == 0:
        first_col = [common_cols[0]]
        cand = PKCandidate(
            columns=first_col, arity=1, is_unique=True, verified_full_data=True,
            sampled_ranking_used=False, uniqueness_rate_src=1.0, uniqueness_rate_tgt=1.0,
            null_rate_src=0.0, null_rate_tgt=0.0, duplicates_src=0, duplicates_tgt=0,
            null_keys_src=0, null_keys_tgt=0, overlap_count=0, overlap_rate=1.0,
            confidence=0.80, score=0.80, reason="Both Source and Target datasets are empty (0 rows)",
        )
        return first_col, 100.0, [cand]

    use_sampled_ranking = max(na, nb) > cfg.pk_large_table_threshold
    rank_src = src_norm
    rank_tgt = tgt_norm
    rank_na = na
    rank_nb = nb

    if use_sampled_ranking:
        target_sample = max(10_000, min(cfg.pk_sample_size, cfg.pk_large_table_threshold))
        stride_a = max(1, na // target_sample)
        stride_b = max(1, nb // target_sample)
        rank_src = "__pk_sample_src"
        rank_tgt = "__pk_sample_tgt"
        con.execute(f"DROP TABLE IF EXISTS {qident(rank_src)}")
        con.execute(f"DROP TABLE IF EXISTS {qident(rank_tgt)}")
        con.execute(
            f"CREATE TEMP TABLE {qident(rank_src)} AS "
            f"SELECT * FROM {qident(src_norm)} WHERE (__row_id % {stride_a}) = 1 LIMIT {target_sample}"
        )
        con.execute(
            f"CREATE TEMP TABLE {qident(rank_tgt)} AS "
            f"SELECT * FROM {qident(tgt_norm)} WHERE (__row_id % {stride_b}) = 1 LIMIT {target_sample}"
        )
        rank_na = int(con.execute(f"SELECT COUNT(*) FROM {qident(rank_src)}").fetchone()[0])
        rank_nb = int(con.execute(f"SELECT COUNT(*) FROM {qident(rank_tgt)}").fetchone()[0])
        print(
            f"   ⚡ Large dataset ({max(na, nb):,} rows > {cfg.pk_large_table_threshold:,}): "
            f"ranking PK candidates on deterministic sample ({rank_na:,} src / {rank_nb:,} tgt rows)...",
            flush=True,
        )

    try:
        # Phase 1: Single-column distinctness & null-rate screening
        valid_cols: List[str] = []
        col_rank_scores: Dict[str, float] = {}
        for col in common_cols:
            qc = qident(col)
            sa_null, sa_dist = con.execute(
                f"SELECT COUNT(*) FILTER (WHERE {qc} IS NULL), COUNT(DISTINCT {qc}) FROM {qident(rank_src)}"
            ).fetchone()
            sb_null, sb_dist = con.execute(
                f"SELECT COUNT(*) FILTER (WHERE {qc} IS NULL), COUNT(DISTINCT {qc}) FROM {qident(rank_tgt)}"
            ).fetchone()
            null_ratio_a = sa_null / max(rank_na, 1)
            null_ratio_b = sb_null / max(rank_nb, 1)
            if null_ratio_a < 0.90 and null_ratio_b < 0.90:
                valid_cols.append(col)
            id_bonus = 0.08 if any(tok in col.upper() for tok in ("_ID", "ID", "KEY", "CODE", "NUM", "SKU")) else 0.0
            col_rank_scores[col] = (
                (sa_dist / max(rank_na, 1))
                + (sb_dist / max(rank_nb, 1))
                - 0.8 * (null_ratio_a + null_ratio_b)
                + id_bonus
            )

        if not valid_cols:
            if cfg.require_reliable_pk:
                raise KeyReviewRequiredError(
                    "Auto-PK review required: every common column has >= 90% NULL values.",
                    candidates=[],
                )
            valid_cols = list(common_cols)

        ranked_pool = sorted(valid_cols, key=lambda c: col_rank_scores[c], reverse=True)[:PK_CANDIDATE_POOL]
        max_k = min(len(ranked_pool), PK_MAX_COMBO)

        sampled_candidates: List[PKCandidate] = []
        zero_masks: List[int] = []

        for k in range(1, max_k + 1):
            arity_unique_hits: List[PKCandidate] = []
            combos = list(itertools.combinations(range(len(ranked_pool)), k))
            # Cap combinatorial explosion at higher arities
            max_combos_for_arity = 60 if k == 1 else (90 if k == 2 else 50)
            for comb_idx in combos[:max_combos_for_arity]:
                mask = 0
                for i in comb_idx:
                    mask |= 1 << i
                # Only prune supersets when exact full data already certified uniqueness!
                # When using sampled ranking, a sample-unique column might have an out-of-sample duplicate,
                # so we still keep at least top composite fallbacks or verify before pruning!
                if (not use_sampled_ranking) and any((z & mask) == z for z in zero_masks):
                    continue

                cols = [ranked_pool[i] for i in comb_idx]
                cand = evaluate_key_combination_exact(
                    con,
                    rank_src,
                    rank_tgt,
                    cols,
                    rank_na,
                    rank_nb,
                    verified_full_data=(not use_sampled_ranking),
                    sampled_ranking_used=use_sampled_ranking,
                )
                sampled_candidates.append(cand)
                if cand.is_unique:
                    zero_masks.append(mask)
                    if cand.overlap_rate >= 0.50:
                        arity_unique_hits.append(cand)

            # In exact mode, if we already found a full-data-certified unique key with strong overlap, stop early!
            if (not use_sampled_ranking) and arity_unique_hits:
                arity_unique_hits.sort(key=lambda c: (c.score, c.overlap_rate), reverse=True)
                best = arity_unique_hits[0]
                all_sorted = sorted(sampled_candidates, key=lambda c: (c.is_unique, c.score), reverse=True)
                print(f"🔍 Auto-detected Primary Key ({best.arity} column(s)): {best.columns}", flush=True)
                print("   ↳ Exact full-data verification: 0 duplicate rows and 0 null keys in both files", flush=True)
                return best.columns, best.overlap_rate * 100.0, all_sorted[:10]

        # Sort ranked candidates and run mandatory EXACT FULL-DATA verification on top candidates when sampled
        sampled_candidates.sort(key=lambda c: (c.is_unique, c.score, c.overlap_rate, -c.arity), reverse=True)

        verified_candidates: List[PKCandidate] = []
        if use_sampled_ranking:
            print("   🔍 Verifying top ranked PK candidates against 100% of full Source & Target datasets...", flush=True)
            for cand in sampled_candidates[:12]:
                exact_cand = evaluate_key_combination_exact(
                    con,
                    src_norm,
                    tgt_norm,
                    cand.columns,
                    na,
                    nb,
                    verified_full_data=True,
                    sampled_ranking_used=True,
                )
                verified_candidates.append(exact_cand)
                # Stop verifying further once we certify a 100% unique full-data key with strong overlap
                if exact_cand.is_unique and exact_cand.overlap_rate >= 0.50:
                    break
            verified_candidates.sort(key=lambda c: (c.is_unique, c.score, c.overlap_rate, -c.arity), reverse=True)
        else:
            verified_candidates = sampled_candidates[:10]

        if not verified_candidates:
            raise KeyReviewRequiredError(
                "Auto-PK review required: no valid key combinations could be evaluated.",
                candidates=[],
            )

        best = verified_candidates[0]
        # Reliability gate: reject weak/unusable keys instead of silently proceeding with garbage or all columns
        both_non_empty = (na > 0 and nb > 0)
        too_many_nulls = max(best.null_rate_src, best.null_rate_tgt) > 0.25
        zero_overlap = both_non_empty and best.overlap_count == 0
        very_low_uniqueness = min(best.uniqueness_rate_src, best.uniqueness_rate_tgt) < 0.50

        if cfg.require_reliable_pk and (too_many_nulls or zero_overlap or very_low_uniqueness):
            reasons = []
            if zero_overlap:
                reasons.append("0 overlapping keys between Source and Target")
            if too_many_nulls:
                reasons.append(
                    f"excessive NULL rate (src={best.null_rate_src * 100:.1f}%, tgt={best.null_rate_tgt * 100:.1f}%)"
                )
            if very_low_uniqueness:
                reasons.append(
                    f"low key uniqueness (src={best.uniqueness_rate_src * 100:.1f}%, tgt={best.uniqueness_rate_tgt * 100:.1f}%)"
                )
            raise KeyReviewRequiredError(
                f"Auto-PK review required: best candidate {best.columns} is unreliable ({'; '.join(reasons)}). "
                f"Please specify --keys explicitly.",
                candidates=[c.to_dict() for c in verified_candidates[:8]],
            )

        print(f"🔍 Auto-detected Primary Key ({best.arity} column(s)): {best.columns}", flush=True)
        if best.is_unique:
            print("   ↳ Exact full-data check: 0 duplicate rows and 0 null keys in both files", flush=True)
        else:
            avg_u = 50.0 * (best.uniqueness_rate_src + best.uniqueness_rate_tgt)
            print(f"   ↳ Exact full-data uniqueness: {avg_u:.2f}% (dup policy={cfg.dup_mode!r})", flush=True)

        return best.columns, best.overlap_rate * 100.0, verified_candidates[:10]
    finally:
        if use_sampled_ranking:
            con.execute("DROP TABLE IF EXISTS __pk_sample_src")
            con.execute("DROP TABLE IF EXISTS __pk_sample_tgt")
