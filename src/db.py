"""Camada SQLite para produtos, ofertas ativas, histórico de preços e publicações."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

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

            CREATE INDEX IF NOT EXISTS idx_ofertas_prod_mkt_ativa
                ON ofertas(produto_id, marketplace, ativa);
            CREATE INDEX IF NOT EXISTS idx_historico_prod
                ON historico_precos(produto_id, coletado_em);
            CREATE INDEX IF NOT EXISTS idx_cupons_mkt_ativo
                ON cupons(marketplace, ativo);
            CREATE INDEX IF NOT EXISTS idx_campanhas_ativo
                ON campanhas(ativo, atualizado_em);
            """
        )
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
                notas,
                flag_exemplo,
                now,
                now,
            ),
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
    produto_id: str | None = None, db_path: Path = DB_PATH
) -> list[dict[str, Any]]:
    """Retorna produtos com ofertas ordenadas pelo menor preço e métricas históricas."""
    with get_connection(db_path) as conn:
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
            ofertas = [dict(row) for row in offer_rows]

            hist_row = conn.execute(
                """
                SELECT
                    MIN(preco) AS menor_historico,
                    AVG(preco) AS media_historica,
                    COUNT(*) AS total_registros,
                    COUNT(DISTINCT substr(coletado_em, 1, 10)) AS dias_historico
                FROM historico_precos
                WHERE produto_id = ?
                """,
                (pid,),
            ).fetchone()

            melhor_oferta = ofertas[0] if ofertas else None
            maior_preco = max((o["preco"] for o in ofertas), default=None)

            economia_reais = 0.0
            economia_pct = 0.0
            if melhor_oferta and maior_preco and maior_preco > melhor_oferta["preco"]:
                economia_reais = round(maior_preco - melhor_oferta["preco"], 2)
                economia_pct = round((economia_reais / maior_preco) * 100, 1)

            tem_historico_real = bool(
                hist_row and int(hist_row["dias_historico"] or 0) >= 2
            )
            menor_hist = (
                round(float(hist_row["menor_historico"]), 2)
                if tem_historico_real and hist_row["menor_historico"] is not None
                else None
            )
            media_hist = (
                round(float(hist_row["media_historica"]), 2)
                if tem_historico_real and hist_row["media_historica"] is not None
                else None
            )
            eh_menor_hist = bool(
                tem_historico_real
                and melhor_oferta
                and menor_hist is not None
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
                    "media_historica": media_hist,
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
    ativo: bool = True,
    db_path: Path = DB_PATH,
) -> int:
    """Insere ou atualiza um cupom de desconto por marketplace e código."""
    init_db(db_path)
    now = _now_iso()
    code_clean = codigo.strip().upper()
    flag_ativo = 1 if ativo else 0
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO cupons (
                marketplace, codigo, desconto_texto, compra_minima, desconto_maximo,
                validade, link, origem, observacoes, ativo, criado_em, atualizado_em
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(marketplace, codigo) DO UPDATE SET
                desconto_texto = COALESCE(excluded.desconto_texto, cupons.desconto_texto),
                compra_minima = COALESCE(excluded.compra_minima, cupons.compra_minima),
                desconto_maximo = COALESCE(excluded.desconto_maximo, cupons.desconto_maximo),
                validade = COALESCE(excluded.validade, cupons.validade),
                link = COALESCE(excluded.link, cupons.link),
                origem = COALESCE(excluded.origem, cupons.origem),
                observacoes = COALESCE(excluded.observacoes, cupons.observacoes),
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
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    """Lista cupons salvos filtrando opcionalmente por marketplace e status ativo."""
    init_db(db_path)
    clauses: list[str] = []
    params: list[Any] = []
    if apenas_ativos:
        clauses.append("ativo = 1")
    if marketplace:
        clauses.append("LOWER(marketplace) = LOWER(?)")
        params.append(marketplace)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM cupons {where} ORDER BY atualizado_em DESC, id DESC",
            tuple(params),
        ).fetchall()
        return [dict(r) for r in rows]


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
    db_path: Path = DB_PATH,
) -> int:
    """Atualiza o link de afiliado de um cupom existente e limpa marcador LINK_ORIGEM."""
    from src.link_extractor import detect_marketplace

    init_db(db_path)
    code_clean = codigo.strip().upper()
    now = _now_iso()
    inferred_mkt = marketplace or detect_marketplace(link)
    with get_connection(db_path) as conn:
        if marketplace:
            cur = conn.execute(
                """
                UPDATE cupons
                SET link = ?,
                    observacoes = CASE
                        WHEN observacoes LIKE 'LINK_ORIGEM:%' THEN NULL
                        ELSE observacoes
                    END,
                    ativo = 1,
                    atualizado_em = ?
                WHERE UPPER(codigo) = ? AND LOWER(marketplace) = LOWER(?)
                """,
                (link.strip(), now, code_clean, marketplace),
            )
        else:
            cur = conn.execute(
                """
                UPDATE cupons
                SET link = ?,
                    marketplace = CASE
                        WHEN (marketplace IS NULL OR marketplace = 'Outros') AND ? IS NOT NULL THEN ?
                        ELSE marketplace
                    END,
                    observacoes = CASE
                        WHEN observacoes LIKE 'LINK_ORIGEM:%' THEN NULL
                        ELSE observacoes
                    END,
                    ativo = 1,
                    atualizado_em = ?
                WHERE UPPER(codigo) = ?
                """,
                (link.strip(), inferred_mkt, inferred_mkt, now, code_clean),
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
