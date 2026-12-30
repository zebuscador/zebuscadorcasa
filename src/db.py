"""Camada SQLite para produtos, ofertas ativas, histórico de preços e publicações."""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from src.config import DB_PATH


def _now_iso() -> str:
    """Retorna timestamp ISO-8601 em UTC sem microssegundos."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def get_connection(db_path: Path = DB_PATH) -> sqlite3.Connection:
    """Abre conexão SQLite com foreign keys ativadas e row_factory dict-like."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(db_path: Path = DB_PATH) -> Path:
    """Cria as tabelas do banco caso ainda não existam."""
    with get_connection(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS produtos (
                id TEXT PRIMARY KEY,
                nome TEXT NOT NULL,
                categoria TEXT NOT NULL,
                marca TEXT,
                destaque TEXT,
                imagem_url TEXT,
                notas TEXT,
                is_exemplo INTEGER DEFAULT 0,
                criado_em TEXT,
                atualizado_em TEXT
            );

            CREATE TABLE IF NOT EXISTS ofertas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                produto_id TEXT NOT NULL,
                marketplace TEXT NOT NULL,
                preco REAL NOT NULL,
                preco_anterior REAL,
                cupom TEXT,
                link_afiliado TEXT NOT NULL,
                vendedor TEXT,
                frete_info TEXT,
                coletado_em TEXT,
                ativa INTEGER DEFAULT 1,
                FOREIGN KEY(produto_id) REFERENCES produtos(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS historico_precos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                produto_id TEXT NOT NULL,
                marketplace TEXT NOT NULL,
                preco REAL NOT NULL,
                coletado_em TEXT,
                FOREIGN KEY(produto_id) REFERENCES produtos(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS publicacoes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                produto_id TEXT NOT NULL,
                canal TEXT NOT NULL,
                status TEXT NOT NULL,
                mensagem_id TEXT,
                publicado_em TEXT,
                FOREIGN KEY(produto_id) REFERENCES produtos(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS cupons (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                marketplace TEXT NOT NULL,
                codigo TEXT NOT NULL,
                desconto_texto TEXT,
                compra_minima TEXT,
                desconto_maximo TEXT,
                validade TEXT,
                link TEXT,
                origem TEXT,
                observacoes TEXT,
                ativo INTEGER DEFAULT 1,
                criado_em TEXT,
                atualizado_em TEXT,
                UNIQUE(marketplace, codigo)
            );

            CREATE TABLE IF NOT EXISTS bot_state (
                chave TEXT PRIMARY KEY,
                valor TEXT NOT NULL,
                atualizado_em TEXT
            );

            CREATE TABLE IF NOT EXISTS campanhas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                marketplace TEXT NOT NULL,
                titulo TEXT NOT NULL,
                desconto_texto TEXT,
                descricao TEXT,
                cupom TEXT,
                link_afiliado TEXT NOT NULL,
                validade TEXT,
                ativo INTEGER DEFAULT 1,
                criado_em TEXT,
                atualizado_em TEXT
            );

            CREATE TABLE IF NOT EXISTS curadoria_itens (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cupom_codigo TEXT NOT NULL,
                cupom_id INTEGER,
                marketplace TEXT NOT NULL DEFAULT 'Mercado Livre',
                item_ext_id TEXT,
                titulo TEXT NOT NULL,
                url_produto TEXT NOT NULL,
                preco REAL,
                preco_anterior REAL,
                desconto_pct INTEGER,
                preco_com_cupom REAL,
                imagem_url TEXT,
                vendedor TEXT,
                avaliacao REAL,
                total_avaliacoes INTEGER,
                frete_info TEXT,
                pagina_origem TEXT,
                nicho_avaliado TEXT,
                status TEXT NOT NULL DEFAULT 'capturado',
                ia_relevante INTEGER,
                ia_score INTEGER,
                ia_categoria TEXT,
                ia_motivo TEXT,
                produto_cadastrado_id TEXT,
                capturado_em TEXT,
                atualizado_em TEXT,
                UNIQUE(cupom_codigo, url_produto)
            );

            CREATE INDEX IF NOT EXISTS idx_ofertas_prod_mkt_ativa
                ON ofertas(produto_id, marketplace, ativa);
            CREATE INDEX IF NOT EXISTS idx_historico_prod
                ON historico_precos(produto_id, coletado_em);
            CREATE INDEX IF NOT EXISTS idx_cupons_mkt_ativo
                ON cupons(marketplace, ativo);
            CREATE INDEX IF NOT EXISTS idx_campanhas_ativo
                ON campanhas(ativo, atualizado_em);
            CREATE INDEX IF NOT EXISTS idx_curadoria_cupom_status
                ON curadoria_itens(cupom_codigo, status);
            """
        )
        existing_cols = {
            row["name"] for row in conn.execute("PRAGMA table_info(cupons)").fetchall()
        }
        if "titulo" not in existing_cols:
            conn.execute("ALTER TABLE cupons ADD COLUMN titulo TEXT;")
        if "expira_em" not in existing_cols:
            conn.execute("ALTER TABLE cupons ADD COLUMN expira_em TEXT;")
    return db_path


def upsert_produto(
    produto_id: str,
    nome: str,
    categoria: str,
    marca: str | None = None,
    destaque: str | None = None,
    imagem_url: str | None = None,
    notas: str | None = None,
    is_exemplo: bool = False,
    db_path: Path = DB_PATH,
) -> None:
    """Insere ou atualiza um produto mantendo criado_em original."""
    now = _now_iso()
    flag_exemplo = 1 if is_exemplo else 0
    clear_notas = notas == ""
    notas_val = None if clear_notas else notas
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO produtos (
                id, nome, categoria, marca, destaque, imagem_url, notas,
                is_exemplo, criado_em, atualizado_em
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                nome = excluded.nome,
                categoria = excluded.categoria,
                marca = COALESCE(excluded.marca, produtos.marca),
                destaque = COALESCE(excluded.destaque, produtos.destaque),
                imagem_url = COALESCE(excluded.imagem_url, produtos.imagem_url),
                notas = COALESCE(excluded.notas, produtos.notas),
                is_exemplo = excluded.is_exemplo,
                atualizado_em = excluded.atualizado_em
            """,
            (
                produto_id,
                nome,
                categoria,
                marca,
                destaque,
                imagem_url,
                notas_val,
                flag_exemplo,
                now,
                now,
            ),
        )
        if clear_notas:
            conn.execute(
                "UPDATE produtos SET notas = NULL WHERE id = ?",
                (produto_id,),
            )


def registrar_oferta(
    produto_id: str,
    marketplace: str,
    preco: float,
    link_afiliado: str,
    preco_anterior: float | None = None,
    cupom: str | None = None,
    vendedor: str | None = None,
    frete_info: str | None = None,
    coletado_em: str | None = None,
    substituir_historico_hoje: bool = False,
    db_path: Path = DB_PATH,
) -> int:
    """Desativa ofertas anteriores do mesmo marketplace e registra oferta + histórico."""
    timestamp = coletado_em or _now_iso()
    with get_connection(db_path) as conn:
        exists = conn.execute(
            "SELECT 1 FROM produtos WHERE id = ?", (produto_id,)
        ).fetchone()
        if not exists:
            raise ValueError(
                f"Produto '{produto_id}' não encontrado. Cadastre-o antes com add-product."
            )

        conn.execute(
            """
            UPDATE ofertas
            SET ativa = 0
            WHERE produto_id = ? AND marketplace = ? AND ativa = 1
            """,
            (produto_id, marketplace),
        )
        cur = conn.execute(
            """
            INSERT INTO ofertas (
                produto_id, marketplace, preco, preco_anterior, cupom,
                link_afiliado, vendedor, frete_info, coletado_em, ativa
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
            """,
            (
                produto_id,
                marketplace,
                float(preco),
                float(preco_anterior) if preco_anterior is not None else None,
                cupom or None,
                link_afiliado,
                vendedor or None,
                frete_info or None,
                timestamp,
            ),
        )
        if substituir_historico_hoje:
            conn.execute(
                """
                DELETE FROM historico_precos
                WHERE produto_id = ? AND marketplace = ?
                  AND substr(coletado_em, 1, 10) = substr(?, 1, 10)
                """,
                (produto_id, marketplace, timestamp),
            )
        conn.execute(
            """
            INSERT INTO historico_precos (produto_id, marketplace, preco, coletado_em)
            VALUES (?, ?, ?, ?)
            """,
            (produto_id, marketplace, float(preco), timestamp),
        )
        conn.execute(
            "UPDATE produtos SET atualizado_em = ? WHERE id = ?",
            (timestamp, produto_id),
        )
        return int(cur.lastrowid)


def registrar_historico(
    produto_id: str,
    marketplace: str,
    preco: float,
    coletado_em: str,
    db_path: Path = DB_PATH,
) -> None:
    """Insere um ponto histórico sem alterar as ofertas ativas atuais."""
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO historico_precos (produto_id, marketplace, preco, coletado_em)
            VALUES (?, ?, ?, ?)
            """,
            (produto_id, marketplace, float(preco), coletado_em),
        )


def seed_from_json(seed_path: Path, db_path: Path = DB_PATH) -> int:
    """Importa produtos, ofertas ativas e histórico de um arquivo JSON inicial."""
    init_db(db_path)
    payload = json.loads(seed_path.read_text(encoding="utf-8"))
    produtos = payload.get("produtos", [])
    imported = 0

    with get_connection(db_path) as conn:
        for item in produtos:
            pid = item["id"]
            conn.execute("DELETE FROM historico_precos WHERE produto_id = ?", (pid,))
            conn.execute("DELETE FROM ofertas WHERE produto_id = ?", (pid,))

    for item in produtos:
        pid = item["id"]
        upsert_produto(
            produto_id=pid,
            nome=item["nome"],
            categoria=item["categoria"],
            marca=item.get("marca"),
            destaque=item.get("destaque"),
            imagem_url=item.get("imagem_url"),
            notas=item.get("notas"),
            is_exemplo=bool(item.get("is_exemplo", True)),
            db_path=db_path,
        )
        for hist in item.get("historico", []):
            registrar_historico(
                produto_id=pid,
                marketplace=hist["marketplace"],
                preco=float(hist["preco"]),
                coletado_em=hist["coletado_em"],
                db_path=db_path,
            )
        for oferta in item.get("ofertas", []):
            registrar_oferta(
                produto_id=pid,
                marketplace=oferta["marketplace"],
                preco=float(oferta["preco"]),
                link_afiliado=oferta["link_afiliado"],
                preco_anterior=oferta.get("preco_anterior"),
                cupom=oferta.get("cupom"),
                vendedor=oferta.get("vendedor"),
                frete_info=oferta.get("frete_info"),
                coletado_em=oferta.get("coletado_em"),
                db_path=db_path,
            )
        imported += 1
    return imported


def listar_comparativos(
    produto_id: str | None = None,
    db_path: Path = DB_PATH,
    ref_date: date | None = None,
) -> list[dict[str, Any]]:
    """Retorna produtos com ofertas ordenadas pelo menor preço efetivo e métricas históricas."""
    from src.coupon_parser import calculate_coupon_discount
    from src.link_extractor import classify_affiliate_link

    today_iso = (ref_date or date.today()).isoformat()
    with get_connection(db_path) as conn:
        coupon_rows = conn.execute(
            "SELECT * FROM cupons ORDER BY ativo DESC, atualizado_em DESC, id DESC"
        ).fetchall()
        by_mkt_code: dict[tuple[str, str], dict[str, Any]] = {}
        by_code: dict[str, dict[str, Any]] = {}
        for cr in coupon_rows:
            cdict = dict(cr)
            code_u = str(cdict.get("codigo") or "").strip().upper()
            mkt_l = str(cdict.get("marketplace") or "").strip().lower()
            if not code_u:
                continue
            by_mkt_code.setdefault((mkt_l, code_u), cdict)
            by_code.setdefault(code_u, cdict)

        if produto_id:
            prod_rows = conn.execute(
                "SELECT * FROM produtos WHERE id = ? ORDER BY atualizado_em DESC",
                (produto_id,),
            ).fetchall()
        else:
            prod_rows = conn.execute(
                "SELECT * FROM produtos ORDER BY atualizado_em DESC, nome ASC"
            ).fetchall()

        comparativos: list[dict[str, Any]] = []
        for prod in prod_rows:
            pid = prod["id"]
            offer_rows = conn.execute(
                """
                SELECT * FROM ofertas
                WHERE produto_id = ? AND ativa = 1
                ORDER BY preco ASC, id DESC
                """,
                (pid,),
            ).fetchall()

            ofertas: list[dict[str, Any]] = []
            for row in offer_rows:
                o = dict(row)
                base_price = round(float(o["preco"]), 2)
                o["preco"] = base_price
                o["preco_final"] = base_price
                o["cupom_info"] = None

                raw_cupom = str(o.get("cupom") or "").strip().upper()
                if raw_cupom:
                    mkt_l = str(o.get("marketplace") or "").strip().lower()
                    cup_row = (
                        by_mkt_code.get((mkt_l, raw_cupom))
                        or by_mkt_code.get(("outros", raw_cupom))
                        or by_code.get(raw_cupom)
                    )
                    if cup_row:
                        exp = str(cup_row.get("expira_em") or "").strip()
                        is_expired = bool(exp and exp < today_iso)
                        if not cup_row.get("ativo") or is_expired:
                            o["cupom"] = None
                        else:
                            raw_cup_link = str(cup_row.get("link") or "").strip()
                            ok_cup_link, _ = classify_affiliate_link(
                                raw_cup_link,
                                cup_row.get("marketplace") or o.get("marketplace"),
                            )
                            valid_cup_link = raw_cup_link if (raw_cup_link and ok_cup_link) else None
                            calc = calculate_coupon_discount(base_price, cup_row)
                            o["cupom"] = raw_cupom
                            o["cupom_info"] = {
                                "id": cup_row["id"],
                                "codigo": raw_cupom,
                                "marketplace": cup_row.get("marketplace"),
                                "titulo": cup_row.get("titulo"),
                                "desconto_texto": cup_row.get("desconto_texto"),
                                "compra_minima": cup_row.get("compra_minima"),
                                "desconto_maximo": cup_row.get("desconto_maximo"),
                                "validade": cup_row.get("validade"),
                                "expira_em": cup_row.get("expira_em"),
                                "link": valid_cup_link,
                                "aplicavel": bool(calc["aplicavel"]),
                                "desconto_reais": float(calc["desconto_reais"]),
                                "preco_com_cupom": float(calc["preco_com_cupom"]),
                                "motivo_nao_aplicavel": calc.get("motivo_nao_aplicavel"),
                            }
                            if calc["aplicavel"]:
                                o["preco_final"] = float(calc["preco_com_cupom"])
                    else:
                        o["cupom"] = raw_cupom

                ofertas.append(o)

            ofertas.sort(
                key=lambda item: (
                    float(item["preco_final"]),
                    float(item["preco"]),
                    -int(item["id"]),
                )
            )

            hist_row = conn.execute(
                """
                SELECT
                    MIN(preco) AS menor_historico,
                    MAX(preco) AS maior_historico,
                    AVG(preco) AS media_historica,
                    MIN(substr(coletado_em, 1, 10)) AS primeiro_registro_em,
                    MAX(substr(coletado_em, 1, 10)) AS ultimo_registro_em,
                    COUNT(*) AS total_registros,
                    COUNT(DISTINCT substr(coletado_em, 1, 10)) AS dias_historico
                FROM historico_precos
                WHERE produto_id = ?
                """,
                (pid,),
            ).fetchone()

            melhor_oferta = ofertas[0] if ofertas else None
            maior_preco = max((float(o["preco_final"]) for o in ofertas), default=None)

            economia_reais = 0.0
            economia_pct = 0.0
            if (
                melhor_oferta
                and maior_preco is not None
                and maior_preco > float(melhor_oferta["preco_final"])
            ):
                economia_reais = round(maior_preco - float(melhor_oferta["preco_final"]), 2)
                economia_pct = round((economia_reais / maior_preco) * 100, 1)

            dias_historico = int(hist_row["dias_historico"] or 0) if hist_row else 0
            tem_historico_real = bool(hist_row and dias_historico >= 2)
            menor_hist = (
                round(float(hist_row["menor_historico"]), 2)
                if tem_historico_real and hist_row["menor_historico"] is not None
                else None
            )
            maior_hist = (
                round(float(hist_row["maior_historico"]), 2)
                if tem_historico_real and hist_row["maior_historico"] is not None
                else None
            )
            media_hist = (
                round(float(hist_row["media_historica"]), 2)
                if tem_historico_real and hist_row["media_historica"] is not None
                else None
            )
            primeiro_registro_em = (
                str(hist_row["primeiro_registro_em"])
                if tem_historico_real and hist_row["primeiro_registro_em"]
                else None
            )
            if tem_historico_real and primeiro_registro_em:
                try:
                    dias_span = (date.today() - date.fromisoformat(primeiro_registro_em)).days
                    dias_monitorados = max(dias_historico, dias_span)
                except ValueError:
                    dias_monitorados = dias_historico
            else:
                dias_monitorados = 0

            eh_menor_hist = bool(
                tem_historico_real
                and melhor_oferta
                and menor_hist is not None
                and maior_hist is not None
                and maior_hist > menor_hist + 0.01
                and melhor_oferta["preco"] <= menor_hist + 0.01
            )

            comparativos.append(
                {
                    "id": pid,
                    "nome": prod["nome"],
                    "categoria": prod["categoria"],
                    "marca": prod["marca"],
                    "destaque": prod["destaque"],
                    "imagem_url": prod["imagem_url"],
                    "notas": prod["notas"],
                    "is_exemplo": bool(prod["is_exemplo"]),
                    "criado_em": prod["criado_em"],
                    "atualizado_em": prod["atualizado_em"],
                    "ofertas": ofertas,
                    "melhor_oferta": melhor_oferta,
                    "maior_preco": maior_preco,
                    "economia_reais": economia_reais,
                    "economia_pct": economia_pct,
                    "menor_historico": menor_hist,
                    "maior_historico": maior_hist,
                    "media_historica": media_hist,
                    "dias_monitorados": dias_monitorados,
                    "primeiro_registro_em": primeiro_registro_em,
                    "total_registros_historico": (
                        int(hist_row["total_registros"]) if hist_row else 0
                    ),
                    "eh_menor_historico": eh_menor_hist,
                }
            )
        return comparativos


def remover_produto(produto_id: str, db_path: Path = DB_PATH) -> bool:
    """Remove um produto pelo ID (cascateando ofertas, histórico e publicações)."""
    with get_connection(db_path) as conn:
        cur = conn.execute("DELETE FROM produtos WHERE id = ?", (produto_id,))
        return cur.rowcount > 0


def obter_oferta(offer_id: int, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    """Busca uma oferta específica pelo ID."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM ofertas WHERE id = ?", (int(offer_id),)
        ).fetchone()
        return dict(row) if row else None


def desativar_oferta_por_id(
    offer_id: int,
    limpar_historico_hoje: bool = True,
    db_path: Path = DB_PATH,
) -> dict[str, Any] | None:
    """Desativa uma oferta ativa específica e opcionalmente remove o registro do dia no histórico."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM ofertas WHERE id = ? AND ativa = 1", (int(offer_id),)
        ).fetchone()
        if not row:
            return None
        oferta = dict(row)
        conn.execute("UPDATE ofertas SET ativa = 0 WHERE id = ?", (int(offer_id),))
        if limpar_historico_hoje and oferta.get("coletado_em"):
            conn.execute(
                """
                DELETE FROM historico_precos
                WHERE produto_id = ? AND marketplace = ? AND preco = ?
                  AND substr(coletado_em, 1, 10) = substr(?, 1, 10)
                """,
                (
                    oferta["produto_id"],
                    oferta["marketplace"],
                    float(oferta["preco"]),
                    str(oferta["coletado_em"]),
                ),
            )
        conn.execute(
            "UPDATE produtos SET atualizado_em = ? WHERE id = ?",
            (_now_iso(), oferta["produto_id"]),
        )
        return oferta


def atualizar_imagem_produto(
    produto_id: str, imagem_url: str | None, db_path: Path = DB_PATH
) -> bool:
    """Atualiza explicitamente a URL da imagem principal de um produto."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        cur = conn.execute(
            "UPDATE produtos SET imagem_url = ?, atualizado_em = ? WHERE id = ?",
            (imagem_url.strip() if imagem_url else None, _now_iso(), produto_id),
        )
        return cur.rowcount > 0


def atualizar_cupom_oferta(
    offer_id: int, cupom: str | None, db_path: Path = DB_PATH
) -> dict[str, Any] | None:
    """Vincula ou remove um código de cupom em uma oferta ativa específica."""
    init_db(db_path)
    cupom_clean = cupom.strip().upper() if cupom and cupom.strip() else None
    now = _now_iso()
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM ofertas WHERE id = ? AND ativa = 1", (int(offer_id),)
        ).fetchone()
        if not row:
            return None
        conn.execute(
            "UPDATE ofertas SET cupom = ? WHERE id = ?",
            (cupom_clean, int(offer_id)),
        )
        conn.execute(
            "UPDATE produtos SET atualizado_em = ? WHERE id = ?",
            (now, row["produto_id"]),
        )
        updated = conn.execute(
            "SELECT * FROM ofertas WHERE id = ?", (int(offer_id),)
        ).fetchone()
        return dict(updated) if updated else None


def listar_produtos_com_cupom(
    codigo: str | None = None, db_path: Path = DB_PATH
) -> list[str]:
    """Lista IDs de produtos com oferta ativa vinculada a algum cupom (ou a um código específico)."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        if codigo and codigo.strip():
            rows = conn.execute(
                """
                SELECT DISTINCT produto_id
                FROM ofertas
                WHERE ativa = 1 AND UPPER(TRIM(COALESCE(cupom, ''))) = ?
                """,
                (codigo.strip().upper(),),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT DISTINCT produto_id
                FROM ofertas
                WHERE ativa = 1 AND TRIM(COALESCE(cupom, '')) != ''
                """
            ).fetchall()
        return [str(r["produto_id"]) for r in rows]


def remover_exemplos(db_path: Path = DB_PATH) -> list[str]:
    """Remove todos os produtos marcados com is_exemplo=1 e retorna os IDs removidos."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT id FROM produtos WHERE is_exemplo = 1 ORDER BY id ASC"
        ).fetchall()
        ids = [row["id"] for row in rows]
        if ids:
            conn.execute("DELETE FROM produtos WHERE is_exemplo = 1")
        return ids


def registrar_publicacao(
    produto_id: str,
    canal: str,
    status: str,
    mensagem_id: str | None = None,
    db_path: Path = DB_PATH,
) -> int:
    """Registra tentativa ou envio de publicação para auditoria."""
    with get_connection(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO publicacoes (produto_id, canal, status, mensagem_id, publicado_em)
            VALUES (?, ?, ?, ?, ?)
            """,
            (produto_id, canal, status, mensagem_id, _now_iso()),
        )
        return int(cur.lastrowid)


def listar_publicacoes_do_dia(
    data_iso: str | None = None,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    """Lista publicações enviadas na data ISO informada (YYYY-MM-DD)."""
    init_db(db_path)
    alvo = (data_iso or date.today().isoformat()).strip()[:10]
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT p.id, p.produto_id, pr.nome AS produto_nome, p.canal, p.status,
                   p.mensagem_id, p.publicado_em
            FROM publicacoes p
            LEFT JOIN produtos pr ON pr.id = p.produto_id
            WHERE substr(p.publicado_em, 1, 10) = ? AND p.status = 'enviado'
            ORDER BY p.publicado_em DESC, p.id DESC
            """,
            (alvo,),
        ).fetchall()
        return [dict(r) for r in rows]


def upsert_cupom(
    marketplace: str,
    codigo: str,
    desconto_texto: str | None = None,
    compra_minima: str | None = None,
    desconto_maximo: str | None = None,
    validade: str | None = None,
    link: str | None = None,
    origem: str | None = None,
    observacoes: str | None = None,
    titulo: str | None = None,
    expira_em: str | None = None,
    ativo: bool = True,
    db_path: Path = DB_PATH,
) -> int:
    """Insere ou atualiza um cupom de desconto por marketplace e código."""
    init_db(db_path)
    now = _now_iso()
    code_clean = codigo.strip().upper()
    flag_ativo = 1 if ativo else 0
    titulo_clean = titulo.strip() if titulo and titulo.strip() else None
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO cupons (
                marketplace, codigo, desconto_texto, compra_minima, desconto_maximo,
                validade, link, origem, observacoes, titulo, expira_em, ativo, criado_em, atualizado_em
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(marketplace, codigo) DO UPDATE SET
                desconto_texto = COALESCE(excluded.desconto_texto, cupons.desconto_texto),
                compra_minima = COALESCE(excluded.compra_minima, cupons.compra_minima),
                desconto_maximo = COALESCE(excluded.desconto_maximo, cupons.desconto_maximo),
                validade = COALESCE(excluded.validade, cupons.validade),
                link = COALESCE(excluded.link, cupons.link),
                origem = COALESCE(excluded.origem, cupons.origem),
                observacoes = COALESCE(excluded.observacoes, cupons.observacoes),
                titulo = COALESCE(cupons.titulo, excluded.titulo),
                expira_em = COALESCE(excluded.expira_em, cupons.expira_em),
                ativo = excluded.ativo,
                atualizado_em = excluded.atualizado_em
            """,
            (
                marketplace,
                code_clean,
                desconto_texto,
                compra_minima,
                desconto_maximo,
                validade,
                link,
                origem,
                observacoes,
                titulo_clean,
                expira_em,
                flag_ativo,
                now,
                now,
            ),
        )
        row = conn.execute(
            "SELECT id FROM cupons WHERE marketplace = ? AND codigo = ?",
            (marketplace, code_clean),
        ).fetchone()
        return int(row["id"]) if row else 0


def listar_cupons(
    marketplace: str | None = None,
    apenas_ativos: bool = True,
    apenas_com_link: bool = False,
    apenas_pendentes: bool = False,
    ocultar_expirados: bool = True,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    """Lista cupons salvos com filtros por loja, status, vínculo de link e validade."""
    init_db(db_path)
    clauses: list[str] = []
    params: list[Any] = []
    if apenas_ativos:
        clauses.append("ativo = 1")
    if marketplace:
        clauses.append("LOWER(marketplace) = LOWER(?)")
        params.append(marketplace)
    if apenas_com_link:
        clauses.append("link IS NOT NULL AND TRIM(link) != ''")
    if apenas_pendentes:
        clauses.append("(link IS NULL OR TRIM(link) = '')")
    if ocultar_expirados:
        clauses.append("(expira_em IS NULL OR expira_em >= ?)")
        params.append(date.today().isoformat())
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM cupons {where} ORDER BY atualizado_em DESC, id DESC",
            tuple(params),
        ).fetchall()
        return [dict(r) for r in rows]


def obter_cupom(cupom_id: int, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    """Busca um cupom específico pelo ID."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM cupons WHERE id = ?", (int(cupom_id),)
        ).fetchone()
        return dict(row) if row else None


def obter_cupom_por_codigo(
    codigo: str, db_path: Path = DB_PATH
) -> dict[str, Any] | None:
    """Busca o cupom mais recente pelo código (case-insensitive)."""
    init_db(db_path)
    code_clean = codigo.strip().upper()
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM cupons WHERE UPPER(codigo) = ? ORDER BY ativo DESC, atualizado_em DESC, id DESC LIMIT 1",
            (code_clean,),
        ).fetchone()
        return dict(row) if row else None


def atualizar_cupom_por_id(
    cupom_id: int,
    link: str | None = None,
    titulo: str | None = None,
    validade: str | None = None,
    expira_em: str | None = None,
    db_path: Path = DB_PATH,
) -> bool:
    """Atualiza link afiliado, rótulo curto e/ou validade de um cupom pelo ID."""
    from src.link_extractor import detect_marketplace

    init_db(db_path)
    updates: list[str] = []
    params: list[Any] = []
    if link is not None:
        clean_link = link.strip()
        inferred_mkt = detect_marketplace(clean_link)
        updates.extend(
            [
                "link = ?",
                "marketplace = CASE WHEN (marketplace IS NULL OR marketplace = 'Outros') AND ? IS NOT NULL THEN ? ELSE marketplace END",
                "observacoes = CASE WHEN observacoes LIKE 'LINK_ORIGEM:%' THEN NULL ELSE observacoes END",
            ]
        )
        params.extend([clean_link, inferred_mkt, inferred_mkt])
    if titulo is not None:
        updates.append("titulo = ?")
        params.append(titulo.strip() or None)
    if validade is not None:
        updates.append("validade = ?")
        params.append(validade.strip() or None)
    if expira_em is not None:
        updates.append("expira_em = ?")
        params.append(expira_em.strip() or None)
    if not updates:
        return False

    updates.extend(["ativo = 1", "atualizado_em = ?"])
    params.extend([_now_iso(), int(cupom_id)])
    with get_connection(db_path) as conn:
        cur = conn.execute(
            f"UPDATE cupons SET {', '.join(updates)} WHERE id = ?",
            tuple(params),
        )
        return cur.rowcount > 0


def desativar_cupom(
    codigo: str, marketplace: str | None = None, db_path: Path = DB_PATH
) -> int:
    """Marca um cupom como inativo e retorna a quantidade de linhas alteradas."""
    init_db(db_path)
    code_clean = codigo.strip().upper()
    with get_connection(db_path) as conn:
        if marketplace:
            cur = conn.execute(
                "UPDATE cupons SET ativo = 0, atualizado_em = ? WHERE UPPER(codigo) = ? AND LOWER(marketplace) = LOWER(?)",
                (_now_iso(), code_clean, marketplace),
            )
        else:
            cur = conn.execute(
                "UPDATE cupons SET ativo = 0, atualizado_em = ? WHERE UPPER(codigo) = ?",
                (_now_iso(), code_clean),
            )
        return int(cur.rowcount)


def desativar_cupom_por_id(cupom_id: int, db_path: Path = DB_PATH) -> bool:
    """Marca um cupom específico como inativo pelo ID."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        cur = conn.execute(
            "UPDATE cupons SET ativo = 0, atualizado_em = ? WHERE id = ? AND ativo = 1",
            (_now_iso(), int(cupom_id)),
        )
        return cur.rowcount > 0


def desativar_todos_cupons(db_path: Path = DB_PATH) -> int:
    """Desativa todos os cupons ativos e retorna quantos foram desativados."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        cur = conn.execute(
            "UPDATE cupons SET ativo = 0, atualizado_em = ? WHERE ativo = 1",
            (_now_iso(),),
        )
        return int(cur.rowcount)


def atualizar_link_cupom(
    codigo: str,
    link: str,
    marketplace: str | None = None,
    titulo: str | None = None,
    db_path: Path = DB_PATH,
) -> int:
    """Atualiza o link de afiliado (e rótulo opcional) de um cupom existente."""
    from src.link_extractor import detect_marketplace

    init_db(db_path)
    code_clean = codigo.strip().upper()
    now = _now_iso()
    inferred_mkt = marketplace or detect_marketplace(link)
    titulo_clause = ", titulo = ?" if titulo is not None else ""
    titulo_clean = titulo.strip() or None if titulo is not None else None
    with get_connection(db_path) as conn:
        if marketplace:
            params: list[Any] = [link.strip()]
            if titulo is not None:
                params.append(titulo_clean)
            params.extend([now, code_clean, marketplace])
            cur = conn.execute(
                f"""
                UPDATE cupons
                SET link = ?{titulo_clause},
                    observacoes = CASE
                        WHEN observacoes LIKE 'LINK_ORIGEM:%' THEN NULL
                        ELSE observacoes
                    END,
                    ativo = 1,
                    atualizado_em = ?
                WHERE UPPER(codigo) = ? AND LOWER(marketplace) = LOWER(?)
                """,
                tuple(params),
            )
        else:
            params = [link.strip(), inferred_mkt, inferred_mkt]
            if titulo is not None:
                params.append(titulo_clean)
            params.extend([now, code_clean])
            cur = conn.execute(
                f"""
                UPDATE cupons
                SET link = ?,
                    marketplace = CASE
                        WHEN (marketplace IS NULL OR marketplace = 'Outros') AND ? IS NOT NULL THEN ?
                        ELSE marketplace
                    END{titulo_clause},
                    observacoes = CASE
                        WHEN observacoes LIKE 'LINK_ORIGEM:%' THEN NULL
                        ELSE observacoes
                    END,
                    ativo = 1,
                    atualizado_em = ?
                WHERE UPPER(codigo) = ?
                """,
                tuple(params),
            )
        return int(cur.rowcount)


def criar_campanha(
    marketplace: str,
    titulo: str,
    link_afiliado: str,
    desconto_texto: str | None = None,
    descricao: str | None = None,
    cupom: str | None = None,
    validade: str | None = None,
    db_path: Path = DB_PATH,
) -> int:
    """Cria uma campanha/vitrine de loja em oferta e retorna seu ID."""
    init_db(db_path)
    now = _now_iso()
    cupom_clean = cupom.strip().upper() if cupom else None
    with get_connection(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO campanhas (
                marketplace, titulo, desconto_texto, descricao, cupom,
                link_afiliado, validade, ativo, criado_em, atualizado_em
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
            """,
            (
                marketplace,
                titulo.strip(),
                desconto_texto.strip() if desconto_texto else None,
                descricao.strip() if descricao else None,
                cupom_clean,
                link_afiliado.strip(),
                validade.strip() if validade else None,
                now,
                now,
            ),
        )
        return int(cur.lastrowid)


def listar_campanhas(
    apenas_ativos: bool = True, db_path: Path = DB_PATH
) -> list[dict[str, Any]]:
    """Lista campanhas/lojas cadastradas."""
    init_db(db_path)
    where = "WHERE ativo = 1" if apenas_ativos else ""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM campanhas {where} ORDER BY atualizado_em DESC, id DESC"
        ).fetchall()
        return [dict(r) for r in rows]


def obter_campanha(campanha_id: int, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    """Busca uma campanha específica pelo ID."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM campanhas WHERE id = ?", (int(campanha_id),)
        ).fetchone()
        return dict(row) if row else None


def desativar_campanha_por_id(campanha_id: int, db_path: Path = DB_PATH) -> bool:
    """Marca uma campanha específica como inativa pelo ID."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        cur = conn.execute(
            "UPDATE campanhas SET ativo = 0, atualizado_em = ? WHERE id = ? AND ativo = 1",
            (_now_iso(), int(campanha_id)),
        )
        return cur.rowcount > 0


def desativar_todas_campanhas(db_path: Path = DB_PATH) -> int:
    """Desativa todas as campanhas ativas e retorna quantas foram desativadas."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        cur = conn.execute(
            "UPDATE campanhas SET ativo = 0, atualizado_em = ? WHERE ativo = 1",
            (_now_iso(),),
        )
        return int(cur.rowcount)


def atualizar_campanha(
    campanha_id: int,
    titulo: str | None = None,
    desconto_texto: str | None = None,
    descricao: str | None = None,
    cupom: str | None = None,
    validade: str | None = None,
    link_afiliado: str | None = None,
    marketplace: str | None = None,
    db_path: Path = DB_PATH,
) -> bool:
    """Atualiza os campos informados de uma campanha existente."""
    init_db(db_path)
    updates: list[str] = []
    params: list[Any] = []

    if titulo is not None:
        updates.append("titulo = ?")
        params.append(titulo.strip())
    if desconto_texto is not None:
        updates.append("desconto_texto = ?")
        params.append(desconto_texto.strip() or None)
    if descricao is not None:
        updates.append("descricao = ?")
        params.append(descricao.strip() or None)
    if cupom is not None:
        updates.append("cupom = ?")
        params.append(cupom.strip().upper() or None)
    if validade is not None:
        updates.append("validade = ?")
        params.append(validade.strip() or None)
    if link_afiliado is not None:
        updates.append("link_afiliado = ?")
        params.append(link_afiliado.strip())
    if marketplace is not None:
        updates.append("marketplace = ?")
        params.append(marketplace.strip())

    if not updates:
        return False

    updates.append("atualizado_em = ?")
    params.append(_now_iso())
    params.append(int(campanha_id))

    with get_connection(db_path) as conn:
        cur = conn.execute(
            f"UPDATE campanhas SET {', '.join(updates)} WHERE id = ?",
            tuple(params),
        )
        return cur.rowcount > 0


def get_bot_state(
    chave: str, default: str | None = None, db_path: Path = DB_PATH
) -> str | None:
    """Lê um valor persistido de estado do bot (ex.: last_update_id)."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT valor FROM bot_state WHERE chave = ?", (chave,)
        ).fetchone()
        return str(row["valor"]) if row else default


def set_bot_state(chave: str, valor: str, db_path: Path = DB_PATH) -> None:
    """Salva um valor persistido de estado do bot."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO bot_state (chave, valor, atualizado_em)
            VALUES (?, ?, ?)
            ON CONFLICT(chave) DO UPDATE SET
                valor = excluded.valor,
                atualizado_em = excluded.atualizado_em
            """,
            (chave, valor, _now_iso()),
        )


# --- CURADORIA DE PRODUTOS ELEGÍVEIS DE CUPONS ---

_CURADORIA_STATUS_VALIDOS = {
    "capturado",
    "aprovado_ia",
    "rejeitado_ia",
    "selecionado",
    "descartado",
    "cadastrado",
}


def normalize_curadoria_url(url: str) -> tuple[str, str | None]:
    """Remove tracking/fragmentos de URLs de produto e extrai o ID MLB quando existir."""
    raw = str(url or "").strip()
    if not raw:
        return "", None
    parsed = urlsplit(raw)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return "", None
    # Remove query strings de tracking e fragmento; preserva o caminho canônico do produto
    clean_path = re.sub(r"/{2,}", "/", parsed.path).rstrip("/")
    clean_url = urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), clean_path, "", ""))
    ext_match = re.search(r"(MLB-?\d{6,})", clean_url, re.IGNORECASE)
    item_ext_id = ext_match.group(1).replace("-", "").upper() if ext_match else None
    return clean_url, item_ext_id


def upsert_curadoria_itens(
    cupom_codigo: str,
    itens: list[dict[str, Any]],
    marketplace: str = "Mercado Livre",
    cupom_id: int | None = None,
    pagina_origem: str | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Salva/atualiza itens capturados vinculados a um cupom sem apagar status ou notas da IA."""
    from src.coupon_parser import calculate_coupon_discount

    init_db(db_path)
    codigo = str(cupom_codigo or "").strip().upper()
    if not codigo:
        raise ValueError("Código do cupom é obrigatório.")
    mkt = str(marketplace or "Mercado Livre").strip() or "Mercado Livre"

    cupom_row = (
        obter_cupom(cupom_id, db_path=db_path)
        if cupom_id is not None
        else obter_cupom_por_codigo(codigo, db_path=db_path)
    )
    resolved_cupom_id = int(cupom_row["id"]) if cupom_row else cupom_id
    now = _now_iso()

    inseridos = 0
    atualizados = 0
    ignorados = 0

    with get_connection(db_path) as conn:
        for raw in itens:
            titulo = re.sub(r"\s+", " ", str(raw.get("titulo") or "")).strip()
            clean_url, item_ext_id = normalize_curadoria_url(str(raw.get("url_produto") or ""))
            if len(titulo) < 3 or not clean_url:
                ignorados += 1
                continue

            preco_val: float | None = None
            if raw.get("preco") is not None:
                try:
                    p = float(raw["preco"])
                    preco_val = round(p, 2) if p > 0 else None
                except (TypeError, ValueError):
                    preco_val = None

            preco_ant_val: float | None = None
            if raw.get("preco_anterior") is not None:
                try:
                    pa = float(raw["preco_anterior"])
                    preco_ant_val = round(pa, 2) if pa > 0 else None
                except (TypeError, ValueError):
                    preco_ant_val = None

            desc_pct_val: int | None = None
            if raw.get("desconto_pct") is not None:
                try:
                    d = int(round(float(raw["desconto_pct"])))
                    desc_pct_val = d if 0 < d < 100 else None
                except (TypeError, ValueError):
                    desc_pct_val = None
            elif preco_ant_val and preco_val and preco_ant_val > preco_val:
                desc_pct_val = int(round((1 - preco_val / preco_ant_val) * 100))

            preco_com_cupom: float | None = None
            if preco_val and cupom_row:
                calc = calculate_coupon_discount(preco_val, cupom_row)
                if calc.get("aplicavel") and calc.get("preco_com_cupom"):
                    preco_com_cupom = round(float(calc["preco_com_cupom"]), 2)

            imagem_url = str(raw.get("imagem_url") or "").strip() or None
            if imagem_url and not imagem_url.startswith(("http://", "https://")):
                imagem_url = None
            vendedor = str(raw.get("vendedor") or "").strip()[:120] or None

            avaliacao_val: float | None = None
            if raw.get("avaliacao") is not None:
                try:
                    av = float(raw["avaliacao"])
                    avaliacao_val = round(av, 2) if 0 < av <= 5.0 else None
                except (TypeError, ValueError):
                    avaliacao_val = None

            total_av_val: int | None = None
            if raw.get("total_avaliacoes") is not None:
                try:
                    ta = int(raw["total_avaliacoes"])
                    total_av_val = ta if ta >= 0 else None
                except (TypeError, ValueError):
                    total_av_val = None

            frete_info = str(raw.get("frete_info") or "").strip()[:120] or None
            pag_origem = str(pagina_origem or raw.get("pagina_origem") or "").strip()[:500] or None

            existing = conn.execute(
                "SELECT id FROM curadoria_itens WHERE cupom_codigo = ? AND url_produto = ?",
                (codigo, clean_url),
            ).fetchone()

            if existing:
                conn.execute(
                    """
                    UPDATE curadoria_itens
                    SET cupom_id = COALESCE(?, cupom_id),
                        marketplace = ?,
                        item_ext_id = COALESCE(?, item_ext_id),
                        titulo = ?,
                        preco = COALESCE(?, preco),
                        preco_anterior = COALESCE(?, preco_anterior),
                        desconto_pct = COALESCE(?, desconto_pct),
                        preco_com_cupom = COALESCE(?, preco_com_cupom),
                        imagem_url = COALESCE(?, imagem_url),
                        vendedor = COALESCE(?, vendedor),
                        avaliacao = COALESCE(?, avaliacao),
                        total_avaliacoes = COALESCE(?, total_avaliacoes),
                        frete_info = COALESCE(?, frete_info),
                        pagina_origem = COALESCE(?, pagina_origem),
                        atualizado_em = ?
                    WHERE id = ?
                    """,
                    (
                        resolved_cupom_id,
                        mkt,
                        item_ext_id,
                        titulo[:260],
                        preco_val,
                        preco_ant_val,
                        desc_pct_val,
                        preco_com_cupom,
                        imagem_url,
                        vendedor,
                        avaliacao_val,
                        total_av_val,
                        frete_info,
                        pag_origem,
                        now,
                        int(existing["id"]),
                    ),
                )
                atualizados += 1
            else:
                conn.execute(
                    """
                    INSERT INTO curadoria_itens (
                        cupom_codigo, cupom_id, marketplace, item_ext_id, titulo, url_produto,
                        preco, preco_anterior, desconto_pct, preco_com_cupom, imagem_url,
                        vendedor, avaliacao, total_avaliacoes, frete_info, pagina_origem,
                        status, capturado_em, atualizado_em
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'capturado', ?, ?)
                    """,
                    (
                        codigo,
                        resolved_cupom_id,
                        mkt,
                        item_ext_id,
                        titulo[:260],
                        clean_url,
                        preco_val,
                        preco_ant_val,
                        desc_pct_val,
                        preco_com_cupom,
                        imagem_url,
                        vendedor,
                        avaliacao_val,
                        total_av_val,
                        frete_info,
                        pag_origem,
                        now,
                        now,
                    ),
                )
                inseridos += 1

        total_cupom = int(
            conn.execute(
                "SELECT COUNT(*) FROM curadoria_itens WHERE cupom_codigo = ?",
                (codigo,),
            ).fetchone()[0]
        )

    return {
        "cupom_codigo": codigo,
        "cupom_id": resolved_cupom_id,
        "marketplace": mkt,
        "inseridos": inseridos,
        "atualizados": atualizados,
        "ignorados": ignorados,
        "total_cupom": total_cupom,
    }


def listar_curadoria_resumo(db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    """Retorna o resumo de itens capturados agrupado por cupom."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT
                ci.cupom_codigo,
                MAX(ci.cupom_id) AS cupom_id,
                MAX(ci.marketplace) AS marketplace,
                COUNT(*) AS total,
                SUM(CASE WHEN ci.status = 'capturado' THEN 1 ELSE 0 END) AS capturados,
                SUM(CASE WHEN ci.status = 'aprovado_ia' THEN 1 ELSE 0 END) AS aprovados_ia,
                SUM(CASE WHEN ci.status = 'selecionado' THEN 1 ELSE 0 END) AS selecionados,
                SUM(CASE WHEN ci.status = 'cadastrado' THEN 1 ELSE 0 END) AS cadastrados,
                SUM(CASE WHEN ci.status = 'rejeitado_ia' THEN 1 ELSE 0 END) AS rejeitados_ia,
                SUM(CASE WHEN ci.status = 'descartado' THEN 1 ELSE 0 END) AS descartados,
                MAX(ci.atualizado_em) AS ultima_captura,
                c.desconto_texto AS cupom_desconto_texto,
                c.validade AS cupom_validade,
                c.expira_em AS cupom_expira_em,
                c.ativo AS cupom_ativo,
                c.titulo AS cupom_titulo,
                c.link AS cupom_link
            FROM curadoria_itens ci
            LEFT JOIN cupons c
              ON c.id = ci.cupom_id
              OR (ci.cupom_id IS NULL AND UPPER(c.codigo) = ci.cupom_codigo AND c.marketplace = ci.marketplace)
            GROUP BY ci.cupom_codigo
            ORDER BY MAX(ci.atualizado_em) DESC
            """
        ).fetchall()
    return [dict(r) for r in rows]


def listar_curadoria_itens(
    cupom_codigo: str | None = None,
    status: str | None = None,
    busca: str | None = None,
    preco_min: float | None = None,
    preco_max: float | None = None,
    ordenacao: str = "score",
    limit: int = 300,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    """Lista itens capturados com filtros de cupom, status, busca textual e faixa de preço."""
    init_db(db_path)
    clauses: list[str] = []
    params: list[Any] = []

    if cupom_codigo and cupom_codigo.strip().upper() not in ("", "TODOS"):
        clauses.append("ci.cupom_codigo = ?")
        params.append(cupom_codigo.strip().upper())

    st = (status or "").strip().lower()
    if st == "destaques":
        clauses.append("ci.status IN ('aprovado_ia', 'selecionado')")
    elif st and st != "todos":
        clauses.append("ci.status = ?")
        params.append(st)

    if busca and busca.strip():
        like = f"%{busca.strip().lower()}%"
        clauses.append(
            "(LOWER(ci.titulo) LIKE ? OR LOWER(COALESCE(ci.vendedor, '')) LIKE ? "
            "OR LOWER(COALESCE(ci.ia_categoria, '')) LIKE ? "
            "OR LOWER(COALESCE(ci.ia_motivo, '')) LIKE ? "
            "OR LOWER(ci.cupom_codigo) LIKE ?)"
        )
        params.extend([like, like, like, like, like])

    if preco_min is not None:
        clauses.append("COALESCE(ci.preco_com_cupom, ci.preco, 0) >= ?")
        params.append(float(preco_min))

    if preco_max is not None:
        clauses.append("COALESCE(ci.preco_com_cupom, ci.preco, 9999999) <= ?")
        params.append(float(preco_max))

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    order_map = {
        "score": "COALESCE(ci.ia_score, -1) DESC, COALESCE(ci.preco_com_cupom, ci.preco, 9999999) ASC, ci.id DESC",
        "preco_asc": "COALESCE(ci.preco_com_cupom, ci.preco, 9999999) ASC, COALESCE(ci.ia_score, -1) DESC",
        "preco_desc": "COALESCE(ci.preco_com_cupom, ci.preco, -1) DESC, COALESCE(ci.ia_score, -1) DESC",
        "desconto": "COALESCE(ci.desconto_pct, -1) DESC, COALESCE(ci.ia_score, -1) DESC",
        "recente": "ci.atualizado_em DESC, ci.id DESC",
    }
    order_sql = order_map.get(ordenacao, order_map["score"])
    safe_limit = max(1, min(int(limit or 300), 1000))
    params.append(safe_limit)

    with get_connection(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT ci.*, c.desconto_texto AS cupom_desconto_texto, c.validade AS cupom_validade
            FROM curadoria_itens ci
            LEFT JOIN cupons c ON c.id = ci.cupom_id
            {where_sql}
            ORDER BY {order_sql}
            LIMIT ?
            """,
            tuple(params),
        ).fetchall()
    return [dict(r) for r in rows]


def obter_curadoria_item(item_id: int, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    """Obtém um item capturado pelo ID."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM curadoria_itens WHERE id = ?",
            (int(item_id),),
        ).fetchone()
        return dict(row) if row else None


def atualizar_curadoria_ia_lote(
    updates: list[dict[str, Any]],
    nicho_avaliado: str,
    min_score: int = 65,
    db_path: Path = DB_PATH,
) -> dict[str, int]:
    """Grava avaliações da IA sem sobrescrever itens já marcados como selecionado/cadastrado."""
    init_db(db_path)
    now = _now_iso()
    aprovados = 0
    rejeitados = 0
    preservados = 0

    with get_connection(db_path) as conn:
        for ev in updates:
            item_id = int(ev["id"])
            row = conn.execute(
                "SELECT status FROM curadoria_itens WHERE id = ?",
                (item_id,),
            ).fetchone()
            if not row:
                continue

            relevante = bool(ev.get("relevante"))
            score = max(0, min(100, int(ev.get("score") or 0)))
            categoria = str(ev.get("categoria") or "").strip()[:60] or None
            motivo = str(ev.get("motivo") or "").strip()[:120] or None
            current_status = str(row["status"] or "")

            if current_status in ("selecionado", "cadastrado"):
                new_status = current_status
                preservados += 1
            elif relevante and score >= int(min_score):
                new_status = "aprovado_ia"
                aprovados += 1
            else:
                new_status = "rejeitado_ia"
                rejeitados += 1

            conn.execute(
                """
                UPDATE curadoria_itens
                SET ia_relevante = ?,
                    ia_score = ?,
                    ia_categoria = ?,
                    ia_motivo = ?,
                    nicho_avaliado = ?,
                    status = ?,
                    atualizado_em = ?
                WHERE id = ?
                """,
                (
                    1 if relevante else 0,
                    score,
                    categoria,
                    motivo,
                    nicho_avaliado,
                    new_status,
                    now,
                    item_id,
                ),
            )

    return {
        "aprovados": aprovados,
        "rejeitados": rejeitados,
        "preservados": preservados,
    }


def atualizar_curadoria_item_status(
    item_id: int,
    status: str,
    produto_cadastrado_id: str | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, Any] | None:
    """Atualiza manualmente o status de um item de curadoria."""
    init_db(db_path)
    st = str(status or "").strip().lower()
    if st not in _CURADORIA_STATUS_VALIDOS:
        raise ValueError(f"Status inválido: {status}")
    with get_connection(db_path) as conn:
        if produto_cadastrado_id is not None:
            conn.execute(
                """
                UPDATE curadoria_itens
                SET status = ?, produto_cadastrado_id = ?, atualizado_em = ?
                WHERE id = ?
                """,
                (st, produto_cadastrado_id, _now_iso(), int(item_id)),
            )
        else:
            conn.execute(
                """
                UPDATE curadoria_itens
                SET status = ?, atualizado_em = ?
                WHERE id = ?
                """,
                (st, _now_iso(), int(item_id)),
            )
        row = conn.execute(
            "SELECT * FROM curadoria_itens WHERE id = ?",
            (int(item_id),),
        ).fetchone()
        return dict(row) if row else None


def limpar_curadoria_cupom(
    cupom_codigo: str,
    apenas_rejeitados: bool = False,
    db_path: Path = DB_PATH,
) -> int:
    """Remove itens capturados de um cupom (todos ou apenas rejeitados/descartados)."""
    init_db(db_path)
    codigo = str(cupom_codigo or "").strip().upper()
    with get_connection(db_path) as conn:
        if apenas_rejeitados:
            cur = conn.execute(
                """
                DELETE FROM curadoria_itens
                WHERE cupom_codigo = ? AND status IN ('rejeitado_ia', 'descartado')
                """,
                (codigo,),
            )
        else:
            cur = conn.execute(
                "DELETE FROM curadoria_itens WHERE cupom_codigo = ?",
                (codigo,),
            )
        return int(cur.rowcount or 0)
