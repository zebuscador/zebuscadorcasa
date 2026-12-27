"""CLI unificada do projeto Zé Buscador Casa."""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from src.ai_matcher import check_gemini_api
from src.build_site import build_site_data
from src.card_gen import generate_cards_for_product
from src.config import DB_PATH, OUTPUT_DIR, SEED_PATH, SITE_DATA_DIR
from src.content_gen import format_brl, generate_content_for_product
from src.coupon_parser import parse_forwarded_coupons
from src.db import (
    desativar_cupom,
    init_db,
    listar_comparativos,
    listar_cupons,
    registrar_oferta,
    remover_exemplos,
    remover_produto,
    seed_from_json,
    upsert_cupom,
    upsert_produto,
)
from src.link_extractor import extract_link_metadata, slugify
from src.pipeline import run_automation_cycle
from src.price_updater import refresh_monitored_prices
from src.scoring import calcular_score_comparativo
from src.shopee_api import (
    check_shopee_api,
    generate_shopee_short_link,
    list_shopee_campaigns,
    search_shopee_extra_commission,
    search_shopee_offers,
    search_shopee_shops,
)
from src.telegram_bot import run_bot
from src.telegram_publisher import check_telegram_connection, publish_to_telegram


def _ensure_utf8_stdout() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def cmd_init(_: argparse.Namespace) -> int:
    db_path = init_db(DB_PATH)
    print(f"Banco SQLite inicializado em: {db_path}")
    return 0


def cmd_seed(args: argparse.Namespace) -> int:
    seed_path = Path(args.file)
    count = seed_from_json(seed_path, db_path=DB_PATH)
    print(f"Importados {count} produtos iniciais de {seed_path} para {DB_PATH}.")
    return 0


def cmd_list(_: argparse.Namespace) -> int:
    comps = listar_comparativos(db_path=DB_PATH)
    if not comps:
        print("Nenhum produto cadastrado. Execute: python -m src.cli seed")
        return 0

    print(f"Total de comparativos: {len(comps)}\n")
    for comp in comps:
        melhor = comp["melhor_oferta"]
        melhor_txt = (
            f"{format_brl(melhor['preco'])} ({melhor['marketplace']})"
            if melhor
            else "sem ofertas"
        )
        econ_txt = (
            f"{format_brl(comp['economia_reais'])} ({comp['economia_pct']:.0f}%)"
            if comp["economia_reais"] > 0
            else "—"
        )
        flag = " [EXEMPLO]" if comp["is_exemplo"] else ""
        print(f"- {comp['id']}{flag}")
        print(f"  Produto : {comp['nome']}")
        print(f"  Melhor  : {melhor_txt} | Economia: {econ_txt} | Lojas: {len(comp['ofertas'])}")
    return 0


def cmd_add_product(args: argparse.Namespace) -> int:
    init_db(DB_PATH)
    upsert_produto(
        produto_id=args.id,
        nome=args.nome,
        categoria=args.categoria,
        marca=args.marca,
        destaque=args.destaque,
        imagem_url=args.imagem_url,
        notas=args.notas,
        is_exemplo=bool(args.exemplo),
        db_path=DB_PATH,
    )
    print(f"Produto '{args.id}' salvo com sucesso (is_exemplo={bool(args.exemplo)}).")
    return 0


def cmd_add_offer(args: argparse.Namespace) -> int:
    init_db(DB_PATH)
    offer_id = registrar_oferta(
        produto_id=args.produto,
        marketplace=args.marketplace,
        preco=args.preco,
        link_afiliado=args.link,
        preco_anterior=args.preco_anterior,
        cupom=args.cupom,
        vendedor=args.vendedor,
        frete_info=args.frete,
        db_path=DB_PATH,
    )
    print(
        f"Oferta #{offer_id} registrada: {args.produto} | {args.marketplace} | {format_brl(args.preco)}"
    )
    return 0


def cmd_generate(args: argparse.Namespace) -> int:
    comps = listar_comparativos(produto_id=args.produto, db_path=DB_PATH)
    if not comps:
        print("Nenhum comparativo encontrado para gerar.")
        return 1

    for comp in comps:
        text_files = generate_content_for_product(comp, output_dir=OUTPUT_DIR)
        card_files = generate_cards_for_product(comp, output_dir=OUTPUT_DIR)
        print(f"[OK] {comp['id']} -> {OUTPUT_DIR / comp['id']}")
        for label, path in {**text_files, **card_files}.items():
            print(f"     - {label}: {path.name}")
    return 0


def cmd_build_site(_: argparse.Namespace) -> int:
    json_path, js_path, total = build_site_data(db_path=DB_PATH, site_data_dir=SITE_DATA_DIR)
    print(f"Site atualizado com {total} comparativos:")
    print(f"  - {json_path}")
    print(f"  - {js_path}")
    return 0


def cmd_publish_telegram(args: argparse.Namespace) -> int:
    send_mode = bool(args.send and not args.dry_run)
    result = publish_to_telegram(
        produto_id=args.produto,
        send=send_mode,
        allow_example=bool(args.allow_example),
        db_path=DB_PATH,
        output_dir=OUTPUT_DIR,
    )
    if result["mode"] == "dry-run":
        print("=== DRY-RUN TELEGRAM ===")
        print(f"Canal   : {result['chat_id']}")
        print(f"Método  : {result['method']}")
        print(f"Imagem  : {result['photo_path']}")
        print(f"Tamanho : {result['caption_length']} caracteres")
        print("--- Legenda HTML ---")
        print(result["caption"])
        buttons = result.get("buttons") or []
        if buttons:
            print("--- Botões Inline ---")
            for row in buttons:
                print(" | ".join(f"[{btn['text']}]" for btn in row))
    else:
        print(
            f"Publicado no Telegram ({result['chat_id']}) via {result['method']} | message_id={result['message_id']}"
        )
    return 0


def cmd_check_telegram(_: argparse.Namespace) -> int:
    try:
        info = check_telegram_connection()
    except (ValueError, RuntimeError) as exc:
        print(f"[ERRO] {exc}")
        return 1

    bot_handle = f"@{info['bot_username']}" if info["bot_username"] else info["bot_name"]
    print(f"Bot   : {bot_handle} (id={info['bot_id']})")
    print(f"Canal : {info['chat_id']}")

    if not info["chat_ok"]:
        print(f"[ATENÇÃO] Não foi possível acessar o canal: {info['chat_error']}")
        print("Adicione o bot como Administrador no canal com permissão de postar mensagens.")
        return 1

    print(f"Título: {info['chat_title']} ({info['chat_type']})")
    print(f"Status: {info['member_status']} | Pode postar: {'sim' if info['can_post_messages'] else 'não'}")
    if info["ready"]:
        print("[OK] Bot pronto para publicar no canal!")
        return 0

    print("[ATENÇÃO] Adicione o bot como Administrador no canal com permissão de postar mensagens.")
    return 1


def cmd_clear_examples(_: argparse.Namespace) -> int:
    removed_ids = remover_exemplos(db_path=DB_PATH)
    if not removed_ids:
        print("Nenhum produto de exemplo encontrado no banco.")
        return 0

    for pid in removed_ids:
        shutil.rmtree(OUTPUT_DIR / pid, ignore_errors=True)
    print(f"Removidos {len(removed_ids)} produtos de exemplo: {', '.join(removed_ids)}")
    print("Lembre-se de rodar `python -m src.cli build-site` após cadastrar os produtos reais.")
    return 0


def cmd_delete_product(args: argparse.Namespace) -> int:
    deleted = remover_produto(args.id, db_path=DB_PATH)
    if not deleted:
        print(f"Produto '{args.id}' não encontrado.")
        return 1

    shutil.rmtree(OUTPUT_DIR / args.id, ignore_errors=True)
    print(f"Produto '{args.id}' removido com sucesso.")
    return 0


def cmd_inspect_link(args: argparse.Namespace) -> int:
    info = extract_link_metadata(args.url)
    print("=== INSPEÇÃO DE LINK ===")
    print(f"URL informada : {info['url']}")
    print(f"URL final     : {info['final_url']}")
    print(f"HTTP Status   : {info['status_code']}")
    print(f"Marketplace   : {info['marketplace'] or 'Não identificado'}")
    print(f"Afiliado      : {'sim' if info['is_affiliate'] else 'não confirmado'}")
    print(f"Produto       : {info['nome'] or '—'}")
    print(f"Preço         : {format_brl(info['preco']) if info['preco'] is not None else 'Não exposto no HTML (informar manualmente)'}")
    if info.get("preco_pix") is not None:
        print(f"Preço no Pix  : {format_brl(info['preco_pix'])}")
    if info.get("frete_info"):
        print(f"Observação    : {info['frete_info']}")
    print(f"SKU / ID      : {info['sku_ou_id'] or '—'}")
    print(f"Imagem        : {info['imagem_url'] or '—'}")
    if info["erro"]:
        print(f"[ERRO] {info['erro']}")
        return 1
    return 0


def cmd_add_from_links(args: argparse.Namespace) -> int:
    stores_spec = [
        ("Mercado Livre", args.ml, args.ml_preco, args.ml_frete, args.ml_cupom, "--ml-preco"),
        ("Shopee", args.shopee, args.shopee_preco, args.shopee_frete, args.shopee_cupom, "--shopee-preco"),
        ("Magalu", args.magalu, args.magalu_preco, args.magalu_frete, args.magalu_cupom, "--magalu-preco"),
        ("Amazon", args.amazon, args.amazon_preco, args.amazon_frete, args.amazon_cupom, "--amazon-preco"),
    ]
    selected = [s for s in stores_spec if s[1]]
    if not selected:
        print("[ERRO] Informe ao menos um link (--ml, --shopee, --magalu ou --amazon).")
        return 1

    extracted_offers: list[dict[str, object]] = []
    missing_prices: list[str] = []
    best_name = args.nome
    best_image = None

    for marketplace, link, manual_price, frete, cupom, price_flag in selected:
        meta = extract_link_metadata(link)
        price = manual_price if manual_price is not None else meta["preco"]
        if price is None:
            missing_prices.append(f"{marketplace} (use {price_flag})")
        if not best_name and meta["nome"]:
            best_name = meta["nome"]
        if not best_image and meta["imagem_url"]:
            best_image = meta["imagem_url"]

        extracted_offers.append(
            {
                "marketplace": meta["marketplace"] or marketplace,
                "link": link,
                "preco": price,
                "frete": frete or meta.get("frete_info"),
                "cupom": cupom,
            }
        )

    if missing_prices:
        print("[ERRO] Preço não disponível automaticamente para:")
        for item in missing_prices:
            print(f"  - {item}")
        return 1

    if not best_name:
        print("[ERRO] Não foi possível detectar o nome do produto nos links. Informe --nome.")
        return 1

    produto_id = args.id or slugify(best_name)
    init_db(DB_PATH)
    upsert_produto(
        produto_id=produto_id,
        nome=best_name,
        categoria=args.categoria,
        marca=args.marca,
        destaque=args.destaque,
        imagem_url=best_image,
        notas=args.notas,
        is_exemplo=False,
        db_path=DB_PATH,
    )
    for item in extracted_offers:
        offer_id = registrar_oferta(
            produto_id=produto_id,
            marketplace=str(item["marketplace"]),
            preco=float(item["preco"]),  # type: ignore[arg-type]
            link_afiliado=str(item["link"]),
            cupom=str(item["cupom"]) if item["cupom"] else None,
            frete_info=str(item["frete"]) if item["frete"] else None,
            db_path=DB_PATH,
        )
        print(
            f"Oferta #{offer_id} salva: {item['marketplace']} | {format_brl(float(item['preco']))}"  # type: ignore[arg-type]
        )

    comps = listar_comparativos(produto_id=produto_id, db_path=DB_PATH)
    if comps:
        comp = comps[0]
        score_info = calcular_score_comparativo(comp)
        print(
            f"\nProduto '{produto_id}' salvo | Score: {score_info['score']}/100 [{score_info['classificacao']}]"
        )
        for motivo in score_info["motivos"]:
            print(f"  • {motivo}")
    return 0


def cmd_score(args: argparse.Namespace) -> int:
    comps = listar_comparativos(produto_id=args.produto, db_path=DB_PATH)
    if not comps:
        print("Nenhum produto encontrado para pontuar.")
        return 1

    for comp in comps:
        score_info = calcular_score_comparativo(comp)
        flag = " [EXEMPLO]" if comp["is_exemplo"] else ""
        print(
            f"{comp['id']}{flag} -> {score_info['score']}/100 [{score_info['classificacao']}]"
        )
        print(f"  Produto: {comp['nome']}")
        for motivo in score_info["motivos"]:
            print(f"  - {motivo}")
        print()
    return 0


def cmd_research(args: argparse.Namespace) -> int:
    from src.browser_researcher import research_product

    alias_map = {
        "ml": "Mercado Livre",
        "mercadolivre": "Mercado Livre",
        "mercado livre": "Mercado Livre",
        "magalu": "Magalu",
        "magazineluiza": "Magalu",
    }
    lojas: list[str] = []
    for raw in args.lojas.split(","):
        key = raw.strip().lower()
        if not key:
            continue
        mapped = alias_map.get(key)
        if not mapped:
            print(f"[ERRO] Loja não suportada no pesquisador: '{raw.strip()}'. Use ml,magalu.")
            return 1
        if mapped not in lojas:
            lojas.append(mapped)

    if not lojas:
        print("[ERRO] Informe ao menos uma loja em --lojas (ex.: ml,magalu).")
        return 1

    report = research_product(
        query=args.query,
        marketplaces=tuple(lojas),
        max_results=args.max,
        headless=bool(args.headless),
    )

    print(f"=== PESQUISA DE PREÇOS: {report['query']} ===")
    for loja in report["lojas"]:
        print(f"\n[{loja['marketplace']}]")
        if loja["blocked"]:
            print(f"  [BLOQUEADO] {loja['block_reason']}")
            continue
        itens = loja["resultados"]
        if not itens:
            print("  Nenhum resultado relevante encontrado.")
            continue
        for idx, item in enumerate(itens, start=1):
            frete = f" | {item['frete_info']}" if item.get("frete_info") else ""
            print(f"  {idx}. {format_brl(item['preco'])}{frete} — {item['titulo']}")
            print(f"     {item['url']}")

    score_info = report["score"]
    print("\n=== RESUMO & SCORE ===")
    melhor = score_info.get("melhor_oferta")
    if melhor:
        print(
            f"Melhor preço : {format_brl(melhor['preco'])} ({melhor['marketplace']})"
        )
    if score_info.get("economia_reais", 0) > 0:
        print(
            f"Diferença    : {format_brl(score_info['economia_reais'])} ({score_info['economia_pct']:.1f}%)"
        )
    print(f"Score        : {score_info['score']}/100 [{score_info['classificacao']}]")
    print(f"Relatório    : {report['arquivo_relatorio']}")
    return 0


def cmd_coupons(args: argparse.Namespace) -> int:
    if args.desativar:
        count = desativar_cupom(args.desativar, marketplace=args.loja, db_path=DB_PATH)
        if count:
            build_site_data(db_path=DB_PATH, site_data_dir=SITE_DATA_DIR)
            print(f"Cupom '{args.desativar.upper()}' desativado ({count} registro(s)).")
            return 0
        print(f"Cupom '{args.desativar.upper()}' não encontrado.")
        return 1

    cupons = listar_cupons(marketplace=args.loja, apenas_ativos=True, db_path=DB_PATH)
    if not cupons:
        print("Nenhum cupom ativo cadastrado.")
        return 0

    print(f"Total de cupons ativos: {len(cupons)}\n")
    for cp in cupons:
        desc = f" — {cp['desconto_texto']}" if cp.get("desconto_texto") else ""
        regras = [r for r in (cp.get("compra_minima"), cp.get("desconto_maximo"), cp.get("validade")) if r]
        regras_txt = f" | {' / '.join(regras)}" if regras else ""
        print(f"- [{cp['marketplace']}] {cp['codigo']}{desc}{regras_txt}")
        if cp.get("link"):
            print(f"  Link: {cp['link']}")
    return 0


def cmd_import_coupons(args: argparse.Namespace) -> int:
    if args.arquivo:
        raw_text = Path(args.arquivo).read_text(encoding="utf-8")
    elif args.texto:
        raw_text = args.texto
    else:
        print("[ERRO] Informe --texto ou --arquivo com o texto dos cupons.")
        return 1

    cupons = parse_forwarded_coupons(raw_text, origem=args.origem)
    if not cupons:
        print("Nenhum cupom reconhecido no texto informado.")
        return 1

    for cp in cupons:
        upsert_cupom(
            marketplace=cp["marketplace"],
            codigo=cp["codigo"],
            desconto_texto=cp.get("desconto_texto"),
            compra_minima=cp.get("compra_minima"),
            desconto_maximo=cp.get("desconto_maximo"),
            validade=cp.get("validade"),
            link=cp.get("link"),
            origem=cp.get("origem"),
            db_path=DB_PATH,
        )
        print(f"[OK] {cp['marketplace']} | {cp['codigo']} ({cp.get('desconto_texto') or 'sem resumo'})")
    build_site_data(db_path=DB_PATH, site_data_dir=SITE_DATA_DIR)
    print(f"Importados {len(cupons)} cupom(ns) e site atualizado.")
    return 0


def cmd_refresh_prices(args: argparse.Namespace) -> int:
    res = refresh_monitored_prices(force_record=bool(args.force), db_path=DB_PATH)
    print("=== ATUALIZAÇÃO DE PREÇOS ===")
    print(f"Links verificados        : {res['verificados']}")
    print(f"Atualizados / registrados: {len(res['atualizados'])}")
    print(f"Sem alteração            : {len(res['sem_alteracao'])}")
    print(f"Quedas detectadas        : {len(res['alertas_queda'])}")
    for item in res["atualizados"]:
        diff = item["diferenca"]
        sinal = "+" if diff > 0 else ""
        print(
            f"  - {item['produto_id']} ({item['marketplace']}): "
            f"{format_brl(item['preco_anterior'])} -> {format_brl(item['preco_novo'])} ({sinal}{diff:.2f})"
        )
    if res["erros"]:
        print(f"Erros ({len(res['erros'])}):")
        for err in res["erros"]:
            print(f"  ! {err['produto_id']} ({err['marketplace']}): {err['erro']}")
    return 0


def cmd_bot(args: argparse.Namespace) -> int:
    return run_bot(once=bool(args.once), db_path=DB_PATH)


def cmd_painel(args: argparse.Namespace) -> int:
    from src.web_admin import run_web_admin

    return run_web_admin(
        host=args.host,
        port=args.port,
        open_browser=not args.no_browser,
        db_path=DB_PATH,
    )


def cmd_check_shopee(_: argparse.Namespace) -> int:
    try:
        res = check_shopee_api()
    except (ValueError, RuntimeError) as exc:
        print(f"[ERRO] {exc}")
        return 1
    print(f"[OK] Shopee Affiliate Open API conectada! (amostra={res['sample_count']} item(ns))")
    return 0


def cmd_check_gemini(_: argparse.Namespace) -> int:
    try:
        res = check_gemini_api()
    except Exception as exc:
        print(f"[ERRO] {exc}")
        print("Configure GEMINI_API_KEY no arquivo .env para ativar a validação por IA.")
        return 1
    print(f"[OK] Gemini API conectada! (modelo={res['model']} | resposta={res['reply']})")
    return 0


def cmd_shopee_search(args: argparse.Namespace) -> int:
    try:
        if args.extra:
            items = search_shopee_extra_commission(args.keyword, limit=args.limit)
        else:
            items = search_shopee_offers(args.keyword, limit=args.limit)
    except (ValueError, RuntimeError) as exc:
        print(f"[ERRO] {exc}")
        return 1
    if not items:
        print(f"Nenhuma oferta encontrada na Shopee para '{args.keyword}'.")
        return 0
    mode_lbl = " (COMISSÃO EXTRA)" if args.extra else ""
    print(f"=== SHOPEE API{mode_lbl}: {args.keyword} ({len(items)} resultado(s)) ===\n")
    for idx, it in enumerate(items, start=1):
        extra_pct = float(it.get("comissao_extra_pct") or 0.0)
        com_val = float(it.get("comissao_valor") or 0.0)
        extra_seg = ""
        if extra_pct > 0:
            extra_seg = f" ({extra_pct:.1f}% extra" + (f" ≈ {format_brl(com_val)}" if com_val > 0 else "") + ")"
        elif com_val > 0:
            extra_seg = f" (≈ {format_brl(com_val)})"
        shop_txt = f" | Loja: {it['shop_name']}" if it.get("shop_name") else ""
        print(
            f"{idx}. {format_brl(it['preco_min'])} | Comissão {it['comissao_pct']:.1f}%{extra_seg} "
            f"| Vendas: {it['vendas']} | Nota: {it['nota']:.1f}{shop_txt}"
        )
        print(f"   {it['nome']}")
        print(f"   Link afiliado: {it.get('offer_link') or it.get('product_link') or '—'}")
    return 0


def cmd_shopee_shops(args: argparse.Namespace) -> int:
    try:
        shops = search_shopee_shops(args.keyword, limit=args.limit)
    except (ValueError, RuntimeError) as exc:
        print(f"[ERRO] {exc}")
        return 1
    if not shops:
        print(f"Nenhuma loja encontrada na Shopee para '{args.keyword}'.")
        return 0
    print(f"=== SHOPEE LOJAS: {args.keyword or 'geral'} ({len(shops)} resultado(s)) ===\n")
    for idx, sh in enumerate(shops, start=1):
        badge = " [OFICIAL]" if sh.get("is_official") else ""
        cov = float(sh.get("cobertura_extra_pct") or 0.0)
        cov_txt = f" | Cobertura extra: {cov:.0f}%" if cov > 0 else ""
        print(
            f"{idx}. {sh['shop_name']}{badge} | Comissão {sh['comissao_pct']:.1f}%{cov_txt} | Nota: {sh['nota']:.1f}"
        )
        print(f"   Link afiliado: {sh.get('offer_link') or sh.get('original_link') or '—'}")
    return 0


def cmd_shopee_campaigns(args: argparse.Namespace) -> int:
    try:
        camps = list_shopee_campaigns(filtro=args.filtro, limit=args.limit)
    except (ValueError, RuntimeError) as exc:
        print(f"[ERRO] {exc}")
        return 1
    if not camps:
        print(f"Nenhuma campanha/categoria Shopee encontrada para '{args.filtro or 'casa'}'.")
        return 0
    print(f"=== SHOPEE CAMPANHAS/CATEGORIAS ({len(camps)} resultado(s)) ===\n")
    for idx, cp in enumerate(camps, start=1):
        tipo = "CAMPANHA" if cp.get("offer_type") == 1 else "CATEGORIA"
        print(
            f"{idx}. [{tipo}] {cp['offer_name']} | Comissão {cp['comissao_pct']:.1f}%"
        )
        print(f"   Link afiliado: {cp.get('offer_link') or cp.get('original_link') or '—'}")
    return 0


def cmd_shopee_shortlink(args: argparse.Namespace) -> int:
    try:
        short = generate_shopee_short_link(args.url)
    except (ValueError, RuntimeError) as exc:
        print(f"[ERRO] {exc}")
        return 1
    print(f"Link curto oficial: {short}")
    return 0


def cmd_run_cycle(args: argparse.Namespace) -> int:
    res = run_automation_cycle(
        force_record=bool(args.force),
        notify_drops=bool(args.notify_drops),
        git_push=bool(args.push),
        db_path=DB_PATH,
        output_dir=OUTPUT_DIR,
        site_data_dir=SITE_DATA_DIR,
    )
    ref = res["refresh"]
    print("=== CICLO DE AUTOMAÇÃO CONCLUÍDO ===")
    print(f"Links verificados        : {ref['verificados']}")
    print(f"Atualizados / registrados: {len(ref['atualizados'])}")
    print(f"Quedas detectadas        : {len(ref['alertas_queda'])}")
    print(f"Shopee pulados (sem API) : {ref.get('pulados_sem_api', 0)}")
    print(f"Comparativos no site     : {res['site_total']}")
    print(f"Alerta privado Telegram  : {'enviado' if res['notificado_admin'] else 'não enviado'}")
    print(f"Git push                 : {res['git_status']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.cli",
        description="CLI de automação Zé Buscador Casa (@zebuscadorcasa)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Inicializa o banco SQLite")
    p_init.set_defaults(func=cmd_init)

    p_seed = sub.add_parser("seed", help="Popula o banco com produtos iniciais de exemplo")
    p_seed.add_argument("--file", default=str(SEED_PATH), help="Caminho do JSON inicial")
    p_seed.set_defaults(func=cmd_seed)

    p_list = sub.add_parser("list", help="Lista comparativos salvos no banco")
    p_list.set_defaults(func=cmd_list)

    p_add_prod = sub.add_parser("add-product", help="Cadastra ou atualiza um produto")
    p_add_prod.add_argument("--id", required=True, help="Slug único do produto")
    p_add_prod.add_argument("--nome", required=True, help="Nome completo do produto")
    p_add_prod.add_argument("--categoria", required=True, help="Categoria do nicho")
    p_add_prod.add_argument("--marca", default=None)
    p_add_prod.add_argument("--destaque", default=None)
    p_add_prod.add_argument("--imagem-url", default=None)
    p_add_prod.add_argument("--notas", default=None)
    p_add_prod.add_argument("--exemplo", action="store_true", help="Marca como item de exemplo")
    p_add_prod.set_defaults(func=cmd_add_product)

    p_add_offer = sub.add_parser("add-offer", help="Registra preço e link em um marketplace")
    p_add_offer.add_argument("--produto", required=True, help="ID do produto")
    p_add_offer.add_argument("--marketplace", required=True, help="Mercado Livre, Shopee, Magalu ou Amazon")
    p_add_offer.add_argument("--preco", required=True, type=float, help="Preço atual em reais")
    p_add_offer.add_argument("--link", required=True, help="Link oficial de afiliado")
    p_add_offer.add_argument("--preco-anterior", type=float, default=None)
    p_add_offer.add_argument("--cupom", default=None)
    p_add_offer.add_argument("--vendedor", default=None)
    p_add_offer.add_argument("--frete", default=None)
    p_add_offer.set_defaults(func=cmd_add_offer)

    p_gen = sub.add_parser("generate", help="Gera textos e cards PNG em output/")
    p_gen.add_argument("--produto", default=None, help="Gerar apenas para este ID")
    p_gen.set_defaults(func=cmd_generate)

    p_site = sub.add_parser("build-site", help="Atualiza site/data/ofertas.json e ofertas.js")
    p_site.set_defaults(func=cmd_build_site)

    p_pub = sub.add_parser("publish-telegram", help="Simula ou envia oferta ao canal do Telegram")
    p_pub.add_argument("--produto", required=True, help="ID do produto")
    p_pub.add_argument("--dry-run", action="store_true", help="Apenas exibe sem enviar (padrão)")
    p_pub.add_argument("--send", action="store_true", help="Envia de fato via Bot API")
    p_pub.add_argument(
        "--allow-example",
        action="store_true",
        help="Permite enviar mesmo com is_exemplo=True",
    )
    p_pub.set_defaults(func=cmd_publish_telegram)

    p_check = sub.add_parser(
        "check-telegram",
        help="Valida o token do bot e a permissão de postar no canal",
    )
    p_check.set_defaults(func=cmd_check_telegram)

    p_clear = sub.add_parser(
        "clear-examples",
        help="Remove todos os produtos marcados como [EXEMPLO] do banco e de output/",
    )
    p_clear.set_defaults(func=cmd_clear_examples)

    p_del = sub.add_parser("delete-product", help="Remove um produto específico pelo ID")
    p_del.add_argument("--id", required=True, help="Slug do produto a remover")
    p_del.set_defaults(func=cmd_delete_product)

    p_insp = sub.add_parser(
        "inspect-link",
        help="Extrai metadados públicos (nome, preço, imagem, SKU) de um link",
    )
    p_insp.add_argument("url", help="Link curto ou completo do produto/afiliado")
    p_insp.set_defaults(func=cmd_inspect_link)

    p_from_links = sub.add_parser(
        "add-from-links",
        help="Cadastra produto e ofertas extraindo metadados direto dos links",
    )
    p_from_links.add_argument("--categoria", required=True, help="Categoria do nicho")
    p_from_links.add_argument("--id", default=None, help="Slug único (opcional)")
    p_from_links.add_argument("--nome", default=None, help="Nome do produto (opcional se vier do link)")
    p_from_links.add_argument("--marca", default=None)
    p_from_links.add_argument("--destaque", default=None)
    p_from_links.add_argument("--notas", default=None)
    p_from_links.add_argument("--ml", default=None, help="Link Mercado Livre")
    p_from_links.add_argument("--ml-preco", type=float, default=None)
    p_from_links.add_argument("--ml-frete", default=None)
    p_from_links.add_argument("--ml-cupom", default=None)
    p_from_links.add_argument("--shopee", default=None, help="Link Shopee")
    p_from_links.add_argument("--shopee-preco", type=float, default=None)
    p_from_links.add_argument("--shopee-frete", default=None)
    p_from_links.add_argument("--shopee-cupom", default=None)
    p_from_links.add_argument("--magalu", default=None, help="Link Magalu")
    p_from_links.add_argument("--magalu-preco", type=float, default=None)
    p_from_links.add_argument("--magalu-frete", default=None)
    p_from_links.add_argument("--magalu-cupom", default=None)
    p_from_links.add_argument("--amazon", default=None, help="Link Amazon")
    p_from_links.add_argument("--amazon-preco", type=float, default=None)
    p_from_links.add_argument("--amazon-frete", default=None)
    p_from_links.add_argument("--amazon-cupom", default=None)
    p_from_links.set_defaults(func=cmd_add_from_links)

    p_score = sub.add_parser(
        "score",
        help="Calcula o Score (0-100) das ofertas salvas no banco",
    )
    p_score.add_argument("--produto", default=None, help="Filtrar por ID do produto")
    p_score.set_defaults(func=cmd_score)

    p_res = sub.add_parser(
        "research",
        help="Pesquisa preços públicos via Chrome/Edge local (Playwright)",
    )
    p_res.add_argument("query", help="Nome ou modelo exato do produto")
    p_res.add_argument(
        "--lojas",
        default="ml,magalu",
        help="Lojas separadas por vírgula (ex.: ml,magalu)",
    )
    p_res.add_argument("--max", type=int, default=3, help="Máximo de resultados por loja")
    p_res.add_argument(
        "--headless",
        action="store_true",
        help="Executa sem abrir janela visível do navegador",
    )
    p_res.set_defaults(func=cmd_research)

    p_coupons = sub.add_parser("coupons", help="Lista ou desativa cupons salvos no banco")
    p_coupons.add_argument("--loja", default=None, help="Filtrar por marketplace")
    p_coupons.add_argument("--desativar", default=None, help="Código do cupom para desativar")
    p_coupons.set_defaults(func=cmd_coupons)

    p_imp_cp = sub.add_parser(
        "import-coupons",
        help="Importa cupons a partir de texto copiado do Telegram/WhatsApp",
    )
    p_imp_cp.add_argument("--texto", default=None, help="Texto completo da mensagem")
    p_imp_cp.add_argument("--arquivo", default=None, help="Caminho de arquivo .txt")
    p_imp_cp.add_argument("--origem", default=None, help="Nome do canal de origem")
    p_imp_cp.set_defaults(func=cmd_import_coupons)

    p_ref = sub.add_parser(
        "refresh-prices",
        help="Atualiza preços ao vivo dos links monitoráveis e grava histórico diário",
    )
    p_ref.add_argument("--force", action="store_true", help="Força gravação mesmo no mesmo dia")
    p_ref.set_defaults(func=cmd_refresh_prices)

    p_bot = sub.add_parser(
        "bot",
        help="Inicia o assistente privado no Telegram (@zebuscadorcasabot)",
    )
    p_bot.add_argument("--once", action="store_true", help="Executa um único ciclo de polling e encerra")
    p_bot.set_defaults(func=cmd_bot)

    p_painel = sub.add_parser(
        "painel",
        help="Inicia o Painel Web Local em http://127.0.0.1:8765",
    )
    p_painel.add_argument("--host", default="127.0.0.1", help="Endereço local (padrão: 127.0.0.1)")
    p_painel.add_argument("--port", type=int, default=8765, help="Porta local (padrão: 8765)")
    p_painel.add_argument("--no-browser", action="store_true", help="Não abrir o navegador automaticamente")
    p_painel.set_defaults(func=cmd_painel)

    p_chk_sh = sub.add_parser(
        "check-shopee",
        help="Valida App ID e App Secret da Shopee Affiliate Open API",
    )
    p_chk_sh.set_defaults(func=cmd_check_shopee)

    p_chk_gm = sub.add_parser(
        "check-gemini",
        help="Valida a GEMINI_API_KEY para correspondência inteligente de produtos",
    )
    p_chk_gm.set_defaults(func=cmd_check_gemini)

    p_sh_search = sub.add_parser(
        "shopee-search",
        help="Busca produtos na Shopee API já com comissão e link de afiliado",
    )
    p_sh_search.add_argument("keyword", help="Termo de busca (ex.: 'air fryer mondial')")
    p_sh_search.add_argument("--limit", type=int, default=5, help="Quantidade de resultados")
    p_sh_search.add_argument(
        "--extra",
        action="store_true",
        help="Filtra e prioriza mais vendidos com Comissão Extra (AMS)",
    )
    p_sh_search.set_defaults(func=cmd_shopee_search)

    p_sh_shops = sub.add_parser(
        "shopee-shops",
        help="Busca lojas Shopee com comissão turbinada (shopOfferV2)",
    )
    p_sh_shops.add_argument("keyword", nargs="?", default="cozinha", help="Termo de busca (padrão: cozinha)")
    p_sh_shops.add_argument("--limit", type=int, default=8, help="Quantidade de lojas")
    p_sh_shops.set_defaults(func=cmd_shopee_shops)

    p_sh_camps = sub.add_parser(
        "shopee-campaigns",
        help="Lista campanhas e categorias da Shopee (shopeeOfferV2)",
    )
    p_sh_camps.add_argument("filtro", nargs="?", default=None, help="Filtro opcional (ex.: casa, eletro, tudo)")
    p_sh_camps.add_argument("--limit", type=int, default=15, help="Quantidade de resultados")
    p_sh_camps.set_defaults(func=cmd_shopee_campaigns)

    p_sh_link = sub.add_parser(
        "shopee-shortlink",
        help="Gera link curto oficial de afiliado via Shopee API",
    )
    p_sh_link.add_argument("url", help="URL do produto na Shopee")
    p_sh_link.set_defaults(func=cmd_shopee_shortlink)

    p_cycle = sub.add_parser(
        "run-cycle",
        help="Executa ciclo completo: preços, histórico, cards, site, alerta e git push",
    )
    p_cycle.add_argument("--force", action="store_true", help="Força gravação mesmo no mesmo dia")
    p_cycle.add_argument(
        "--notify-drops",
        action="store_true",
        help="Envia alerta privado no Telegram se detectar queda de preço",
    )
    p_cycle.add_argument(
        "--push",
        action="store_true",
        help="Faz commit e push automático de site/data se houver alterações",
    )
    p_cycle.set_defaults(func=cmd_run_cycle)

    return parser


def main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdout()
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
