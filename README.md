# Zé Buscador Casa (`@zebuscadorcasa`)

Operação enxuta e de custo **R$ 0** para garimpar ofertas reais e cupons, comparar preços entre marketplaces (**Mercado Livre, Shopee, Magalu e Amazon**), manter histórico de preços em SQLite, pontuar oportunidades (Score 0–100), gerar cards visuais/roteiros e publicar no **Telegram** (`@zebuscadorcasa`) e no **site comparador no ar**.

- **Site comparador público:** https://zebuscador.github.io/zebuscadorcasa/
- **Repositório GitHub:** https://github.com/zebuscador/zebuscadorcasa
- **Canal Telegram:** https://t.me/zebuscadorcasa
- **Canal WhatsApp:** https://whatsapp.com/channel/0029VbEXmamJkK7Dyl9bg30i
- **Guia completo da marca e decisões atuais:** [brand/GUIA_MARCA.md](brand/GUIA_MARCA.md)
- **Ficha oficial do personagem Zé Buscador:** [brand/personagem/FICHA_ZE_BUSCADOR.md](brand/personagem/FICHA_ZE_BUSCADOR.md)
- **Identificação publicitária (CONAR / CDC Art. 36):** [docs/IDENTIFICACAO_CONTEUDO_PUBLICITARIO.md](docs/IDENTIFICACAO_CONTEUDO_PUBLICITARIO.md)
- **Estratégia de vendas, mercado e roadmap comercial:** [docs/ESTRATEGIA_VENDAS_E_MERCADO.md](docs/ESTRATEGIA_VENDAS_E_MERCADO.md)
- **Planejamento da próxima etapa (Concierge & Radar):** [docs/PROXIMA_ETAPA_CONCIERGE_E_RADAR.md](docs/PROXIMA_ETAPA_CONCIERGE_E_RADAR.md)

---

## Estrutura do Projeto

- `src/` — módulos Python da operação e automação:
  - `config.py`, `db.py` — configuração, leitura de `.env` e banco SQLite (`produtos`, `ofertas`, `historico_precos`, `cupons`, `campanhas`, `publicacoes`, `bot_state`, `curadoria_itens`), enriquecimento de `cupom_info` com `link` afiliado validado e métricas históricas sem falso positivo para preços estáticos (`maior_historico`, `dias_monitorados`, `primeiro_registro_em`)
  - `link_extractor.py` — resolve links curtos (`meli.la`, `s.shopee.com.br`, `onelink.me`), extrai preço cheio + nota Pix no ML, detecta faixa de variação de preço na Shopee (`preco_min`/`preco_max`), imagem/SKU e valida links pessoais de afiliado com `resolve_url_hops` e `classify_affiliate_link` (trava anti-`bit.ly` e links genéricos)
  - `scoring.py` — motor de Score 0–100 (Spread 45 + Cobertura 20 + Histórico multi-dia 25 + Atratividade 10)
  - `browser_researcher.py` — pesquisa assistida via Chrome/Edge local (`Playwright`) com respeito a bloqueios anti-bot
  - `coupon_parser.py` — parser de cupons encaminhados (Telegram ML/Shopee e WhatsApp Magalu) com validade ISO (`expira_em`, incluindo datas e meses por extenso em português como *"mês de dezembro"* e *"até 31 de dezembro"*), cálculo de desconto (`calculate_coupon_discount`), atalhos `Obs:`/`Observação:`, campanhas de loja (`/loja`), detecção automática de anúncios encaminhados sem cupom e edição (`parse_store_campaign_message`, `parse_forwarded_campaign_message`, `parse_campaign_edit_payload`)
  - `price_updater.py` — atualização diária de preços monitoráveis, gravação automática de histórico e proteção de preços manuais de variação da Shopee (`variacoes_manuais`)
  - `shopee_api.py` — cliente oficial plug-and-play da Shopee Affiliate Open API (GraphQL Brasil), busca inteligente Marca + SKU com espaço, garimpo de Comissão Extra (`search_shopee_extra_commission`), lojas com comissão turbinada (`shopOfferV2`), campanhas/categorias (`shopeeOfferV2`), retry automático (`error [10000]: System Error`), conversão automática de links (`convert_shopee_url_to_affiliate`) e diagnóstico detalhado
  - `ai_matcher.py` — auditoria multimodal via Google Gemini API (`google-genai`) com texto + foto e JSON estruturado para confirmar correspondência exata de produto na Shopee (opcional via `GEMINI_API_KEY`)
  - `curation_ai.py` — curadoria multi-nicho em lote via Google Gemini API com JSON estruturado para ranquear os produtos elegíveis de cupons capturados pela extensão Chrome (`curadoria_itens`)
  - `card_gen.py`, `content_gen.py` — gera `card_telegram.png` (`2400×1350`, upgrade de fotos ML `-P.webp` → `-F.webp`, preço riscado com cupom e caixa `Obs.:` com respiro), **Card PNG de Cupom** (`2400×1350`, selo `CUPOM EXCLUSIVO`), `card_feed.png` (4:5), `card_story.png` (9:16), mensagens com `#publi` no início, padrão unificado `Cupom Exclusivo`, **link secundário automático** (`🎟 Ver outros produtos deste cupom`) nos posts de produto (Telegram HTML e WhatsApp) quando o cupom vinculado tem link afiliado validado, roteiro de vídeo e textos prontos para WhatsApp (produto, cupom, resumo de cupons, campanha e Top)
  - `telegram_publisher.py`, `telegram_bot.py` — publicador no canal com botões inline (incluindo botão secundário **`🎟 Ver outros produtos deste cupom`**) e assistente privado (`@zebuscadorcasabot`) travado por `TELEGRAM_ADMIN_USER_ID`, com proteção contra estouro de `PHOTO_CAPTION_LIMIT` (1024) na prévia, edição de produtos (`/editar`, botão `📌 Editar observação`), triagem/publicação individual de cupons com **Card PNG**, botão `📅 Editar validade`, vínculo produto ↔ cupom em 1 clique (filtrado por loja e link afiliado), avisos de variação Shopee, campanhas de loja (`/loja`, `/lojas`, `/editar_loja`, `/apagar_lojas`, Reply), `/top [N]`, botão **📲 Texto p/ WhatsApp** (`/whatsapp`), botão **🌐 Atualizar site**, `/shopee_extra`, `/shopee_lojas`, `/shopee_campanhas`, `/buscar_shopee`, `/subir_site`, `/ciclo` com `git_push=True`, logs no terminal/chat e `/ajuda` com exemplos
  - `build_site.py`, `pipeline.py`, `web_admin.py`, `cli.py` — exportação segura do site (sanitizando links genéricos e cupons expirados), ciclo diário completo (`run-cycle`), `publish_site_to_github` (commit/push de `site/`), backend web local (`FastAPI` em `127.0.0.1:8765` com CORS pronto para extensão Chrome) e CLI unificada
- `admin/` — Painel Web Local (sem Node/build) com abas **Rotina do Dia** (calendário diário de 6 blocos com checklist persistido, alertas e sugestões do catálogo), **Produtos**, **Cupons** (com prévia/download do **Card PNG de Cupom**), **Lojas / Campanhas**, **Garimpo Shopee** e **Curadoria IA** (Fase 2), prévia do card PNG, cópia direta para WhatsApp, botão **`🔑 Copiar só o código`** (técnica das 2 mensagens no WhatsApp), publicação no Telegram e ações globais (`Atualizar preços`, `Subir site`, `Ciclo completo`, `Top`)
- `site/` — comparador estático com barra de atalhos com contadores no topo (**Comparativos**, **Cupons Exclusivos**, **Lojas em Oferta**) + `↑ Topo`, fotos dos produtos (upgrade HD + fallback), caixa discreta `Obs.:`, destaque/filtro/ordenação para produtos com **Cupom Exclusivo**, selo `"Menor preço em X dias"` apenas com queda real, expiração automática client-side de cupons e 3 seções dinâmicas (**Comparativos do dia**, **Lojas e campanhas em oferta** e **Cupons Exclusivos Zé Buscador** em visual de ticket CSS puro), publicado automaticamente via `.github/workflows/pages.yml` (jobs separados `build` + `deploy` em Node.js 24)
- `scripts/` — utilitários Windows (`iniciar_painel.bat` para o painel web local, `iniciar_bot.bat` para o bot Telegram, `iniciar_bot.ps1` e `instalar_agendamento.ps1`)
- `data/` — `seed_produtos.json` e arquivos locais ignorados no Git (`ofertas.db`, `pesquisas/`)
- `output/` — cards PNG e textos gerados por produto (ignorado no Git)
- `brand/` — guia de marca, identidade visual, histórico de decisões e ficha/referências oficiais do personagem (`brand/personagem/`)
- `docs/` — estratégia de vendas, mercado e roadmap (`ESTRATEGIA_VENDAS_E_MERCADO.md`), planejamento futuro (`PROXIMA_ETAPA_CONCIERGE_E_RADAR.md`), guia de identificação publicitária (`IDENTIFICACAO_CONTEUDO_PUBLICITARIO.md`) e PDF oficial do CONAR (`260525_GUIA_INFLUENCIADORES_CONAR_v6.pdf`)

---

## Configuração Inicial (Windows PowerShell)

```powershell
# 1. Criar ambiente virtual e instalar dependências (apenas na primeira vez)
python -m venv .venv
.venv\Scripts\pip.exe install -r requirements.txt

# 2. Copiar o arquivo de exemplo e preencher seus tokens/IDs no .env
Copy-Item .env.example .env

# 3. Inicializar o banco SQLite
.venv\Scripts\python.exe -m src.cli init
```

---

## Fluxo Diário de Operação

### 0. Pelo Painel Web Local (recomendado no PC)
Dê dois cliques em **`scripts\iniciar_painel.bat`** ou rode no terminal:

```powershell
.venv\Scripts\python.exe -m src.cli painel
```

Abre automaticamente em **`http://127.0.0.1:8765`** compartilhando o mesmo `data/ofertas.db` do bot Telegram, com abas para **Produtos**, **Cupons**, **Lojas / Campanhas** e **Garimpo Shopee**, prévia do card PNG, cópia em 1 clique para WhatsApp, publicação no Telegram e botões de **Atualizar preços / Subir site / Ciclo completo / Top**.

### 1. Pelo Assistente Privado no Telegram (`@zebuscadorcasabot`)
Ligue o bot pelo atalho `scripts\iniciar_bot.bat` ou direto no terminal da pasta do projeto (recomendado no Windows sem alterar `ExecutionPolicy`):

```powershell
.venv\Scripts\python.exe -m src.cli bot
```

*(Sempre que houver atualização no código do bot, feche a janela do terminal e abra novamente o `iniciar_bot.bat`.)*

No chat privado do `@zebuscadorcasabot` (travado pelo `TELEGRAM_ADMIN_USER_ID` do `.env`):
- **Encaminhe ou cole mensagens de cupom** (ML, Shopee, WhatsApp Magalu) → salva automaticamente no SQLite. Links genéricos (`bit.ly`) são **bloqueados** de vazar para o canal/site (use `/link_cupom CODIGO https://meli.la/...` para plugar seu link do ML; links da Shopee são convertidos automaticamente pela API).
- **Encaminhe anúncios de promoção de loja inteira sem cupom** (ex.: WAP) ou use `/loja Título | Desconto | https://meli.la/...` → o bot extrai o texto completo do anúncio, bloqueia `bit.ly` e finaliza ao responder (Reply) com o seu `meli.la/...`, permitindo publicar no Telegram e exibir no site (e editar depois via Reply ou `/editar_loja`).
- **Envie links de produto juntos ou 1 por vez:** cole todas as lojas na mesma mensagem, ou use `/novo [categoria]` para mandar uma loja por vez e `/fechar` ao terminar, ou **Responda (Reply)** à prévia de um produto já salvo com outro link para juntar tudo no mesmo comparativo. Ao enviar um link do Mercado Livre ou Magalu sem Shopee, o bot busca opções correspondentes na **Shopee Open API** com link `Ver oferta na Shopee` e botão de adicionar em **1 clique**.
- **Comandos no chat:** `/ajuda`, `/novo`, `/fechar`, `/cancelar`, `/loja`, `/lojas`, `/editar_loja`, `/apagar_lojas`, `/cupons`, `/link_cupom`, `/postar_cupom [CODIGO]`, `/postar_cupons [ml|shopee|magalu]`, `/apagar_cupons`, `/produtos`, `/editar`, `/apagar`, `/publicar <slug>`, `/top [N]`, `/whatsapp [slug]`, `/shopee <busca>`, `/shopee_extra <busca>`, `/shopee_lojas [busca]`, `/shopee_campanhas [filtro]`, `/buscar_shopee [slug]`, `/atualizar`, `/subir_site`, `/ciclo`, `/meu_id`.

### 2. Comandos Principais da CLI

```powershell
# Atualizar preços monitoráveis, gravar histórico, reconstruir site e publicar no GitHub Pages
.venv\Scripts\python.exe -m src.cli run-cycle --push

# Inspecionar um link curto ou cadastrar direto por links
.venv\Scripts\python.exe -m src.cli inspect-link "https://meli.la/1gq7R1F"
.venv\Scripts\python.exe -m src.cli add-from-links --categoria "Cozinha & Eletroportáteis" --ml "https://meli.la/..." --shopee "https://s.shopee.com.br/..." --shopee-preco 199.90

# Consultar Score (0-100), pesquisar via navegador local e atualizar preços
.venv\Scripts\python.exe -m src.cli score
.venv\Scripts\python.exe -m src.cli research "Air Fryer Mondial AFN-40-BI" --lojas ml,magalu
.venv\Scripts\python.exe -m src.cli refresh-prices

# Cupons e integrações (Telegram / Shopee Affiliate Open API)
.venv\Scripts\python.exe -m src.cli coupons
.venv\Scripts\python.exe -m src.cli import-coupons --texto "..."
.venv\Scripts\python.exe -m src.cli check-telegram
.venv\Scripts\python.exe -m src.cli check-shopee
.venv\Scripts\python.exe -m src.cli check-gemini
.venv\Scripts\python.exe -m src.cli shopee-search "air fryer mondial"
.venv\Scripts\python.exe -m src.cli shopee-search "pote hermetico" --extra --limit 8
.venv\Scripts\python.exe -m src.cli shopee-shops "cozinha" --limit 8
.venv\Scripts\python.exe -m src.cli shopee-campaigns
.venv\Scripts\python.exe -m src.cli shopee-shortlink "https://shopee.com.br/..."
```

### 3. Comandos Clássicos (cadastro e publicação manual)

```powershell
.venv\Scripts\python.exe -m src.cli list
.venv\Scripts\python.exe -m src.cli add-product --id "slug" --nome "Nome" --categoria "Categoria"
.venv\Scripts\python.exe -m src.cli add-offer --produto "slug" --marketplace "Magalu" --preco 238.01 --link "https://..."
.venv\Scripts\python.exe -m src.cli generate --produto "slug"
.venv\Scripts\python.exe -m src.cli build-site
.venv\Scripts\python.exe -m src.cli publish-telegram --produto "slug" --dry-run
.venv\Scripts\python.exe -m src.cli publish-telegram --produto "slug" --send
.venv\Scripts\python.exe -m src.cli delete-product --id "slug"
.venv\Scripts\python.exe -m src.cli clear-examples
```

---

## Visualizar o Site Comparador Localmente

```powershell
.venv\Scripts\python.exe -m http.server 8000 --directory site
```
Acesse `http://localhost:8000`.

---

## Extensão do Chrome — Captura de Cupons + Curadoria IA (Fase 2)

A pasta `extensao_curadoria/` contém uma extensão **Manifest V3** (Side Panel) para capturar produtos elegíveis de páginas paginadas de cupom no **Mercado Livre** diretamente para o Painel Web Local (`http://127.0.0.1:8765/#curadoria`).

### Como instalar (uma única vez)
1. Abra `chrome://extensions` no Google Chrome.
2. Ative o **Modo do desenvolvedor** (canto superior direito).
3. Clique em **Carregar sem compactação** e selecione a pasta `extensao_curadoria/`.

### Fluxo diário de uso
1. Inicie o Painel Web Local (`scripts\iniciar_painel.bat`).
2. Abra a lista de produtos elegíveis de um cupom no Mercado Livre e clique no ícone da extensão para abrir o painel lateral.
3. Escolha o cupom vinculado (ou selecione *Outro código / lista livre*).
4. Em cada página, clique em **Capturar produtos desta página** (ou pressione **`Alt+Shift+S`**). Itens duplicados são ignorados/atualizados automaticamente e todos ficam vinculados ao cupom no SQLite.
5. No painel local (`http://127.0.0.1:8765/#curadoria`), rode **🧠 Rodar Curadoria IA** (Gemini) escolhendo o nicho desejado (*Casa, Cozinha & Eletroportáteis*, *Iluminação*, *Ferramentas*, *Tecnologia* ou personalizado).
6. Nos aprovados, clique em **Abrir no ML ↗**, gere seu link pessoal de afiliado (`meli.la/...`), cole no card e clique em **Cadastrar + Cupom**.
