# Guia de Marca & Onboarding — Zé Buscador Casa

- **Marca-mãe (afiliados):** Zé Buscador (`zebuscador`)
- **Nome do perfil:** Zé Buscador Casa
- **Handle:** `@zebuscadorcasa`
- **E-mail oficial:** `zebuscador@gmail.com`
- **Nicho inicial:** Casa, Cozinha & Eletroportáteis
- **Proposta de valor:** Comparar o preço real do mesmo produto entre os principais marketplaces (Mercado Livre, Shopee, Magalu e Amazon) usando histórico de preços — sem promoção falsa.

---

## 0. Status Atual da Operação

### Concluído
- **Marca-mãe & E-mail:** `Zé Buscador` (`zebuscador`) | `zebuscador@gmail.com`.
- **Identidade visual:** ícone minimalista oficial (`brand/avatars/avatar_icone.png`) aplicado nas redes sociais, no site (`site/assets/logo.png`, `site/assets/favicon.png`) e no cabeçalho dos cards PNG.
- **Instagram (`@zebuscadorcasa`):** conta profissional **Creator**, nome `Zé Buscador | Casa, Cozinha e Eletros`, bio configurada (sem nomes de marketplaces) e link apontando para `https://t.me/zebuscadorcasa`.
- **TikTok (`@zebuscadorcasa`):** bio configurada; Display Name atual `Zebuscadorcasa` (aguardando janela de 7 dias para alterar para `Zé Buscador Casa`).
- **Canal Público do Telegram (`@zebuscadorcasa`):** criado em `t.me/zebuscadorcasa` com ícone oficial, bio configurada e mensagem de boas-vindas fixada.
- **Canal do WhatsApp:** criado em `https://whatsapp.com/channel/0029VbEXmamJkK7Dyl9bg30i` com ícone oficial, descrição configurada e primeira mensagem de boas-vindas publicada.
- **Banner OpenGraph do site (`site/assets/og-banner.jpg`):** imagem `1200×630` gerada e configurada com meta tags `og:image` / `twitter:card` no `site/index.html` + botão **Entrar no WhatsApp** no cabeçalho do site comparador.
- **Programas de Afiliados & Canais de Origem (Etapa 1 em andamento):**
  - **Mercado Livre:** e-mail principal atualizado para `zebuscador@gmail.com` e conectado ao Instagram Creator `@zebuscadorcasa`; URL social mantida como `jfelix` (suporte confirmou não ser alterável no mesmo CPF). Canal oficial de afiliados/cupons no Telegram monitorado (`-2098480505`).
  - **Shopee:** conta criada com `zebuscador@gmail.com` + **Shopee Affiliate Open API ATIVA e validada** no `.env` (`check-shopee`, `shopee-search`, `shopee-shortlink`, preço/foto automáticos via link, `/shopee` no bot e atualização diária no `run-cycle`); canais oficiais de nicho no Telegram adicionados.
  - **Magalu (Parceiro/Influenciador):** e-mail alterado para `zebuscador@gmail.com`, vitrine confirmada como `Zebuscador` (`https://www.magazinevoce.com.br/magazinezebuscador/`), bio ajustada e canal oficial de ofertas no WhatsApp adicionado.
  - **Amazon Associados (Etapa 2):** reservado para após ~10 comparativos reais e publicação do site comparador.
- **Operação & Automação (Fases 1, 2 e 3 + ChatOps + Painel Web + Curadoria IA concluídas — atualizado em 30/12/2026):**
  - **Catálogo local atual (`data/ofertas.db` em 30/12/2026):** **19 produtos reais** cadastrados (~R$ 333 ticket médio ML / ~R$ 360 Shopee), **15 cupons exclusivos prontos** com link afiliado validado (`0` pendentes), **2 campanhas de loja ativas** e **1.554 itens elegíveis capturados** (`199` aprovados pela IA em `curadoria_itens`).
  - **Bot privado travado e completo (`@zebuscadorcasabot`):** configurado no `.env` (`TELEGRAM_BOT_TOKEN` + `TELEGRAM_ADMIN_USER_ID`), administrador de `@zebuscadorcasa`, ligado via `scripts/iniciar_bot.bat` (atalho Windows). Inclui:
    - Cadastro rápido multi-loja ou 1 por vez (`/novo` → `/fechar` ou **Reply** à prévia), edição completa de produtos/comparativos (`/editar`, botão `✏️ Editar produto`, remoção/troca de ofertas, `Imagem:`, `/buscar_shopee`) e exclusão em 1–2 toques (`/apagar`, `/apagar_cupons`, `/apagar_lojas`).
    - **Sugestão automática Shopee em 1 clique + validação multimodal por IA:** busca inteligente **Marca + SKU com espaço** (ex.: `wap wl 1800`, suporte a SKUs curtos como `W2`/`K2`), retry automático para `error [10000]: System Error`, auditoria via Google Gemini API (`src/ai_matcher.py`, `GEMINI_API_KEY`, modelo `gemini-4-hydrogen`, `check-gemini`) com texto + miniatura e fallback procedural, link clicável `Ver oferta na Shopee` e logs no console e no Telegram.
    - **Trava anti-`bit.ly`, detecção de variações e conversão automática Shopee:** links genéricos de canais oficiais nunca vazam para o canal ou `site/data/` (`classify_affiliate_link` + sanitização no `build_site.py`); links da Shopee são convertidos automaticamente via Open API. Quando um anúncio da Shopee possui variações com preços diferentes (`preco_max > preco_min`), o bot exibe a faixa completa, pede confirmação manual (`PRECO | LINK`) e o `price_updater.py` (`variacoes_manuais`) **protege preços manuais** contra sobrescrita no `/atualizar` e `/ciclo` (alertando se sair da faixa).
    - **Fluxo completo de cupons (ML/Shopee/Magalu):** triagem oculta de cupons pendentes até vincular link afiliado (`lk_c:`, `ed_c:`, `/link_cupom`), rótulo curto opcional (`titulo`), expiração automática (`expira_em` no SQLite e no navegador), publicação individual (`/postar_cupom [CODIGO]`) e em resumo (`/postar_cupons`), botão **"Ver produtos elegíveis"** + aviso de copiar e colar o cupom no carrinho.
    - **Vínculo produto ↔ cupom em 1 clique:** na tela `✏️ Editar produto`, o botão `🎟 Vincular cupom a uma loja` lista **apenas cupons já aprovados com link afiliado e da mesma loja da oferta** (sem vazar ML na Shopee). O sistema calcula o preço estimado com cupom aplicado (respeitando `% OFF`, `R$ OFF`, compra mínima e teto `desconto_maximo`) e ordena/compara pelo preço estimado, mantendo `ofertas.preco` cheio no banco para preservar o histórico diário e o `price_updater.py`.
    - **Campanhas de loja inteira / vitrine:** `/loja`, `/lojas`, `/editar_loja` (ou **Reply** na prévia da campanha) e `/apagar_lojas`, além de detecção automática de anúncios encaminhados sem cupom preservando o texto criativo completo (com finalização por Reply enviando o `meli.la/...`).
    - **Resumo semanal automático:** comando `/top [N]` (`/resumo`, `/ranking`) gera prévia e posta o ranking das maiores economias com botões inline e opção de atualizar preços antes de publicar.
    - **Publicação direta do Telegram para o site:** `/subir_site` (publica toda a pasta `site/` no GitHub na hora sem rechecar preços) e `/ciclo` (atualiza preços + regera site + `git_push=True`); `/ajuda` inclui exemplos prontos para copiar.
    - **Conformidade `#publi` + Copy pronta pro WhatsApp + Garimpo Shopee turbinado (26/12/2026):** todas as mensagens automáticas (Telegram, WhatsApp, legendas sociais, cupons, campanhas e Top semanal) agora começam com `#publi` logo na primeira linha (e roteiros de vídeo lembram `#publi` desde 0s + selo nativo de IA). Botão **📲 Texto p/ WhatsApp** adicionado nas prévias e confirmações de publicação (envia texto puro com formatação nativa do WhatsApp sem limpar os botões da prévia) + comando `/whatsapp [slug]`. Na Shopee Open API, adicionados `/shopee_extra` (`/extra`), `/shopee_lojas` (`shopOfferV2`) e `/shopee_campanhas` (`shopeeOfferV2`), além de detalhamento de comissão extra e ganho estimado em `R$` no `/shopee`.
    - **Painel Web Local — Fase 1 + Rotina do Dia + Fase 2 Curadoria IA (26–28/12/2026):** interface web local em `http://127.0.0.1:8765` (`src/web_admin.py` + `admin/` + `scripts/iniciar_painel.bat` + CLI `painel`), reutilizando o mesmo `data/ofertas.db` do bot Telegram, com abas **Rotina do Dia** (calendário diário de 6 blocos horários com sugestões dinâmicas sem repetição, alertas de validade/Payday/Top, atalhos 1 clique e checklist persistido no SQLite), **Produtos**, **Cupons**, **Lojas / Campanhas**, **Garimpo Shopee** e **Curadoria IA** integrada à extensão Chrome Manifest V3 (`extensao_curadoria/`) + motor multi-nicho Gemini (`src/curation_ai.py`) com persistência incremental em `curadoria_itens` (não perde marcações nem regasta tokens ao recapturar páginas).
    - **Observação (`Obs.:`), Validade por Extenso, Card PNG de Cupom e `Cupom Exclusivo` (26–28/12/2026):** campo `Obs.:` exibido em todos os canais (Telegram, WhatsApp, social, cards PNG em caixa âmbar suave com respiro e site em caixa discreta) + botões `📌 Editar observação` e `🌐 Atualizar site` na prévia/confirmação; parser de datas/meses por extenso em português (*"mês de dezembro"*, *"até 31 de dezembro"*) + botão `📅 Editar validade`; **Card PNG de Cupom (`2400×1350`, selo `CUPOM EXCLUSIVO`)** no bot e no painel (para evitar preview de produto aleatório do `meli.la` no WhatsApp); padronização **`Cupom Exclusivo`** em todos os canais + botão **`🔑 Copiar só o código`** no Painel Local (para a técnica das 2 mensagens no WhatsApp).
    - **Link e botão secundário da lista do cupom nos posts de produto (30/12/2026):** `cupom_info.link` validado em `src/db.py` + `applied_coupon_list_link` em `src/content_gen.py` + botão inline **`🎟 Ver outros produtos deste cupom`** em `src/telegram_publisher.py` + proteção contra estouro de `PHOTO_CAPTION_LIMIT` (1024) em `_send_preview` (`src/telegram_bot.py`).
  - **Normalização de preços & aviso padronizado:** comparativo normalizado pelo **preço cheio** (no Mercado Livre, o valor no Pix vai como observação em `frete_info`), com o aviso *"Comparativo pelo preço cheio — ao abrir a loja, ainda podem entrar descontos pela forma de pagamento e cupons!"* no site, nos posts do Telegram e na mensagem fixada.
  - **Padrão visual aprovado para Telegram e redes:** `card_telegram.png` em alta resolução (**`2400×1350`**, 2×), upgrade automático de fotos do ML (`-P.webp` → `-F.webp`), preço cheio riscado (`de R$ ...`) quando há cupom aplicado, legenda limpa em blocos e botões inline clicáveis (`inline_keyboard`).
  - **Site Comparador NO AR no GitHub Pages (`https://zebuscador.github.io/zebuscadorcasa/`):**
    - Subtítulo: *"Buscamos os melhores preços disponíveis."*
    - **Fotos reais dos produtos nos cards** (URLs diretas com upgrade `-P.webp` → `-F.webp`, fallback automático, `referrerPolicy="no-referrer"`, `fetchPriority="high"` no primeiro card e `loading="lazy"` abaixo da dobra).
    - **Barra de atalhos com contadores no topo (`Comparativos`, `Cupons Exclusivos`, `Lojas em Oferta`) + links `↑ Topo`**, caixa discreta de `Obs.:`, destaque/filtro/ordenação para produtos com **Cupom Exclusivo** e selo `"Menor preço em X dias"` corrigido (sem falso positivo para preços que nunca variaram).
    - 3 seções dinâmicas: **Comparativos do dia** (com bloco de cupom + botão de copiar + expiração automática client-side via `Temporal`/fallback local + ordenação **"Maior economia"** contemplando também produtos de 1 loja com cupom), **Lojas e campanhas em oferta** (`white-space: pre-line`) e **Cupons Exclusivos Zé Buscador** (visual de ticket em CSS puro + selo `CUPOM EXCLUSIVO` + botão **"Ver produtos elegíveis"** + aviso de aplicar no carrinho).
    - Seção **Transparência e como funciona** com caixas sempre abertas e apenas 2 blocos (links de afiliado e variação dinâmica de preços).
    - Deploy automatizado em `.github/workflows/pages.yml` com jobs separados `build` + `deploy` (`needs: build`) e actions nativas Node.js 24 (`checkout@v7`, `configure-pages@v6`, `upload-pages-artifact@v5`, `deploy-pages@v5`).
  - **Personagem Virtual Oficial "Zé Buscador" (salvo no GitHub em `brand/personagem/`, commit `40844d4`):**
    - Conceito aprovado: **1A — Empolgado** (55 anos, brasileiro, magrelo, óculos fundo de garrafa, cavanhaque grisalho, jaleco branco com bolso terracota `#C85A32`, caneta verde `#1E7A55`, broche de lupa e bancada no galpão).
    - Arquivos oficiais: `FICHA_ZE_BUSCADOR.md` (bíblia completa + bordões + prompts-mestre), `ze_referencia_oficial.jpg`, `ze_ficha_visual.jpg` (prancha 16:9 turnaround + 4 expressões), `ze_pose_apontando_bancada.jpg` e `ze_pose_desastrado_9x16.jpg`.
  - **Conformidade publicitária documentada (`docs/`):** `docs/IDENTIFICACAO_CONTEUDO_PUBLICITARIO.md` + cópia local `docs/260525_GUIA_INFLUENCIADORES_CONAR_v6.pdf` (orientações ML / CONAR / CDC Art. 36: `#publi` logo no início + selo nativo de IA nas redes).
  - **Automação completa:** `link_extractor`, `scoring` (Score 0–100: Spread 45, Cobertura 20, Histórico 25 com 2+ dias reais, Atratividade 10), `browser_researcher`, `coupon_parser`, `price_updater`, `ai_matcher`, `telegram_bot`, `shopee_api` (**conectada e ativa**), `pipeline` (`run-cycle` + `publish_site_to_github`) e scripts Windows (`scripts/`).
- **Decisões técnicas e operacionais registradas:**
  - Mercado Livre (`meli.la`) expõe nome, preço ao vivo (cheio + Pix) e imagem via OpenGraph sem navegador (URL social mantida como `jfelix` por limitação do ML no mesmo CPF).
  - **Shopee Open API (verificado ao vivo no schema GraphQL):** **não** possui endpoint nem campo para cupons exclusivos ou públicos (`voucher`/`coupon`). Expõe apenas `productOfferV2`, `shopOfferV2`, `shopeeOfferV2`, relatórios de conversão e `generateShortLink`.
  - **Regra crítica para links de canais oficiais (`bit.ly`):** links `bit.ly` dos canais do Telegram (mesmo quando a URL final contém `is_affiliate=true`) são genéricos e **não possuem sua tag pessoal de afiliado**. Sempre abrir logado e gerar o `meli.la/...` no ML ou deixar a Shopee API converter; o bot e `build_site.py` reforçam essa trava automaticamente.
  - **Estratégia "Isca + Vitrine" para promoções de loja inteira:** filtrar rigorosamente pelo nicho Casa, Cozinha & Eletroportáteis (ignorar lojas fora do nicho como cosméticos/skincare) e combinar 1 publicação/card da loja (`/loja` ou anúncio encaminhado) com 2–3 produtos campeões da marca.
  - Shopee e Magalu não expõem preço em HTTP simples; não automatizar login/geração de link logado no ML/Magalu nem tentar contornar bloqueios anti-bot ou CAPTCHAs.
  - No Windows, ligar o bot via `scripts\iniciar_bot.bat` (ou `.venv\Scripts\python.exe -m src.cli bot`) e lembrar de fechar e reabrir a janela após atualizar o código do bot.
  - Regra de verdade histórica: média histórica e selo *"Menor histórico"* só são exibidos após **2 ou mais dias distintos** de coleta no SQLite; `ofertas.preco` nunca é sobrescrito por cupons temporários.
  - **Evolução estratégica (19–20/12/2026):**
    - **Foco principal:** ofertas diretas de **1 loja com cupom exclusivo de afiliado (ML)** + **produtos mais vendidos em alta** (que geram volume e comissão diária).
    - **Comparativo entre 2 lojas apenas quando a diferença for grande/inquestionável:** evitar comparações apertadas (ex.: 6%) onde cupons de loja/conta da Shopee variam por usuário e podem inverter o resultado (caso da *Mesa De Jantar Redonda 90cm*).
    - **Diferencial competitivo na interação:** evoluir para o **Bot Concierge** (`"Peça pro Zé buscar / avisar quando baixar"`) e **Radar de Mais Vendidos** (`docs/PROXIMA_ETAPA_CONCIERGE_E_RADAR.md` — reservado para a próxima etapa).
    - **Estratégia de redes sociais (formato programa):** usar o personagem **Zé Buscador** em formato híbrido (abertura/fechamento cômico/desastrado do Zé + foto/card/tela real do produto no meio — nunca deformar produto real por IA e nunca fazer a piada parecer defeito do produto). Grade enxuta: 2 Reels/TikTok por semana (*"Achado do Galpão"*), 1 Carrossel semanal (*"Plantão do Zé / Top da Semana"*), Stories diários (*"Cupom do Dia"* + enquete + Sticker de Link) e criação de **Grupo/Comunidade no WhatsApp** além do Telegram para reduzir atrito com o público de Casa & Cozinha.

  - **Estratégia de vendas, mercado e regras 2026→2027 (consolidado em 30/12/2026 — detalhes em [docs/ESTRATEGIA_VENDAS_E_MERCADO.md](../docs/ESTRATEGIA_VENDAS_E_MERCADO.md)):**
    - **Mercado Livre (11/01/2027):** teto de comissão direta em *Casa* cai de **12% → 8%** (janela de 24h) ou **6%** (janela opcional de 7 dias). **Decisão:** manter janela de **24h (8%)** nos canais de cupom/alerta.
    - **Shopee (alerta fiscal PJ + Comissão Extra):** links externos mantêm base de 3% + Comissão Extra (cookie de 7 dias); em eventual migração para PJ, Comissão Extra exige NFS-e individual contra o CNPJ de cada vendedor pagador.
    - **Cupons de lista mista do ML (regra 80/20):** 80%–85% dos posts são produtos curados no nicho com link/botão secundário automático **`🎟 Ver outros produtos deste cupom`**; 15%–20% lista pura apenas para marca do nicho (`AVANT20OFF`), cupons relâmpago (30%–35% OFF) ou 1 Plantão de Cupons enxuto (3–4 melhores códigos). Sempre testar filtro lateral de categoria na URL do ML antes de gerar `meli.la`.
    - **WhatsApp:** Canal atual (`whatsapp.com/channel/...`, aba *Atualizações*) tem ótima privacidade e histórico de 30 dias; avaliar abertura de **Comunidade / Grupo de Avisos** (aba principal de *Conversas*) para ampliar cliques. Como o WhatsApp não copia códigos clicando no texto, usar o botão **`🔑 Copiar só o código`** do Painel Local (técnica das 2 mensagens) + sempre anexar o **Card PNG de Cupom**.
    - **Marketplaces & Redes (Agora vs. Fase 2):** usar **Shopee Vídeo** já agora (sem mínimo de 1.000 seguidores; base 1,5% + Comissão Extra) e solicitar **Amazon Associados** (19 produtos reais cadastrados); mirar **TikTok Shop** (1.000 seguidores), **YouTube Shopping** (YPP + 5.000 inscritos) e **ML Clips** (10.000+ seguidores) na Fase 2.
    - **Prioridade do backlog futuro:** implementar **Radar Diário de Mais Vendidos ANTES do Bot Concierge**.

### Próximos passos (organizado para continuar em novo chat — jan/2027)
1. **Regra 70/30 — Rotina diária & Topo de funil:** validar constância de 4–5 posts/dia via aba **Rotina do Dia** e iniciar vídeos curtos híbridos do Zé Buscador (*"Achado do Galpão"*) em **Instagram Reels, TikTok, YouTube Shorts e Shopee Vídeo** (marcar selo nativo **"Conteúdo gerado por IA"** e manter `#publi` desde 0s).
2. **WhatsApp & Bio:** avaliar **Comunidade com Grupo de Avisos silenciado** (aba *Conversas*) ao lado do Canal atual e finalizar os 3 links na bio do Instagram/TikTok com rótulos orientados a benefício (`Grátis`).
3. **Marketplaces (pós-11/01/2027):** manter janela de **24h (8%)** no Mercado Livre, **solicitar Amazon Associados** (já com 19 produtos reais e site no ar) e priorizar empate pró-Shopee com **Comissão Extra**.
4. **Telemetria básica:** adicionar `subIds` dinâmicos por canal + consulta a `conversionReport` em `src/shopee_api.py`, analytics gratuito no site (`site/`) e botão **"Compartilhar no WhatsApp"** nos cards.
5. **SEO & Domínio próprio (30–60 dias):** registrar `zebuscador.com.br` e estender `src/build_site.py` para páginas HTML estáticas por produto (`/p/<slug>/`), `Schema.org/Product` (`JSON-LD`), `sitemap.xml` e deep link `?p=<slug>`.
6. **Backlog técnico futuro (60–120 dias):** implementar **Radar Diário de Mais Vendidos antes do Bot Concierge** conforme atualização em [docs/PROXIMA_ETAPA_CONCIERGE_E_RADAR.md](../docs/PROXIMA_ETAPA_CONCIERGE_E_RADAR.md).
7. *(Opcional)* Estudar formatos de curadoria manual de cupons da Shopee e ativar agendamento diário no Windows (`scripts/instalar_agendamento.ps1`).

---

## 1. Bios prontas para copiar e colar

> **Diretriz adotada:** não citar os nomes dos marketplaces nas bios e textos institucionais das redes sociais.

### Instagram (`@zebuscadorcasa`)
- **Nome na bio (Name):** `Zé Buscador | Casa, Cozinha e Eletros`
- **Bio (limite de 150 caracteres):**
```text
🏠 Casa, Cozinha & Eletroportáteis no menor preço REAL
🔎 Comparo e monitoro preços nas maiores lojas
👇 Ofertas verificadas do dia
```
- **Link na bio:** `https://t.me/zebuscadorcasa` *(adicionar o site comparador assim que estiver no ar para exibir os Titles dos links)*

### TikTok (`@zebuscadorcasa` — limite de 80 caracteres)
```text
🏠 Casa & Cozinha no melhor preço REAL 🔎 Comparo e monitoro ofertas.
```

### Canal do Telegram (`@zebuscadorcasa` — até 255 caracteres)
```text
🏠 Casa, Cozinha & Eletroportáteis no melhor preço REAL.
🔎 Comparo e monitoro preços nas maiores lojas
👇 Ofertas verificadas do dia
```

### Canal do WhatsApp (`https://whatsapp.com/channel/0029VbEXmamJkK7Dyl9bg30i`)
- **Nome do Canal:** `Zé Buscador Casa | Ofertas & Cupons`
- **Link oficial:** `https://whatsapp.com/channel/0029VbEXmamJkK7Dyl9bg30i`
- **Formato:** Canal oficial do WhatsApp (apenas administradores enviam mensagens — sem spam e mantendo o foco nas ofertas).
- **Descrição:**
```text
🏠 Casa, Cozinha & Eletroportáteis no menor preço REAL!
🔎 Comparamos e monitoramos preços nas maiores lojas do Brasil.
🎟 Cupons ativos, quedas de preço e achados selecionados (4 a 6 alertas por dia, sem enxurrada).
🔇 Grupo silencioso: só admins postam.
⚠️ #publi • Links de afiliado. Você não paga nada a mais por isso.
```
- **Mensagem de boas-vindas fixada:**
```text
Bem-vindo(a) ao Zé Buscador Casa! 🏠🔎

Aqui não tem metralhadora de link aleatório:
✅ Selecionamos de 4 a 6 ofertas realmente boas por dia (Casa, Cozinha & Eletroportáteis)
✅ Comparamos o mesmo produto nas maiores lojas e monitoramos o histórico real
✅ Quando tem cupom, avisamos certinho — lembre-se de copiar e colar no carrinho!
✅ Comparativo pelo preço cheio: ao abrir a loja ainda podem entrar descontos no Pix e cupons.

🌐 Site comparador com tudo atualizado: https://zebuscador.github.io/zebuscadorcasa/
📲 Canal no Telegram: https://t.me/zebuscadorcasa

⚠️ #publi • Transparência: usamos links de afiliado. Você não paga nada a mais por isso. Preços e estoques podem mudar a qualquer momento.

Salve o grupo nos favoritos / ative as notificações para não perder as melhores quedas! 🔔
```

### Títulos sugeridos para os 3 links na bio do Instagram (sem nomes de marketplaces)
1. `🟢 Ofertas e Cupons no WhatsApp (Grátis)` → link do Canal/Comunidade no WhatsApp
2. `🔎 Ver Ofertas e Cupons de Hoje no Site` → `https://zebuscador.github.io/zebuscadorcasa/`
3. `✈️ Ofertas e Cupons no Telegram (Grátis)` → `https://t.me/zebuscadorcasa`

### Destaques sugeridos no Instagram
1. **Como funciona** (explicando que você compara o mesmo modelo entre lojas + histórico)
2. **Airfryer & Cozinha**
3. **Limpeza & Casa**
4. **Cupons Hoje**
5. **Canal Telegram**

### Mensagem fixada de boas-vindas no Telegram
```text
Bem-vindo(a) ao Zé Buscador Casa! 🏠🔎

Aqui não tem metralhadora de link aleatório:
✅ Comparamos o mesmo produto nas maiores lojas do Brasil
✅ Comparativo pelo preço cheio — ao abrir a loja, ainda podem entrar descontos pela forma de pagamento e cupons!
✅ Monitoramos o histórico real de preços antes de postar
✅ Avisamos quando aparece cupom ou mínima histórica

⚠️ Transparência: usamos links de afiliado. Você não paga nada a mais por isso (os preços e estoques podem mudar a qualquer momento).

Ative as notificações do canal para não perder as quedas de preço de hoje! 🔔
```

---

## 2. Identidade Visual ("Zé Buscador Casa")

| Papel | Nome | Hex | Uso |
| :--- | :--- | :--- | :--- |
| Destaque / Marca | **Terracota** | `#C85A32` | Cabeçalho, categoria, selos de marca |
| Economia / Melhor preço | **Verde Economia** | `#1E7A55` | Borda da loja mais barata, badge `MENOR PREÇO`, banner de economia |
| Fundo principal | **Creme Areia** | `#FAF6F1` | Canvas dos cards e fundo do site |
| Texto principal | **Carvão** | `#1F1D1A` | Títulos, preços e textos principais |
| Texto secundário | **Cinza Quente** | `#5E5850` | Rótulos, avisos, notas e rodapé |
| Cupom / Alerta | **Âmbar** | `#D97706` | Cupons, destaques de exemplo, alertas |

### Avatar / Logotipo Oficial
- **Arquivo mestre (redes sociais e marketplaces):** `brand/avatars/avatar_icone.png` (usar no Instagram, TikTok, Telegram e cadastros de afiliados).
- **Assets do site comparador:** `site/assets/logo.png` (256×256) e `site/assets/favicon.png` (64×64).
- **Padrão multi-nicho:** ao expandir para novos perfis da família **Zé Buscador** (`@zebuscadortech`, `@zebuscadorpet`, etc.), manter a mesma composição da **lupa em creme + selo verde verificado**, alterando apenas o símbolo interno da lupa e a cor de fundo correspondente ao nicho.

---

## 3. Checklist de Cadastro nos Programas de Afiliados

> **Antes de submeter os cadastros:** publique de **3 a 5 comparativos reais** no Instagram, TikTok, Telegram e no seu site comparador gratuito para que os perfis pareçam ativos e confiáveis na análise. Use a conta-mãe **`zebuscador`** (e o e-mail `zebuscador@gmail.com`) nos programas de afiliados para reutilizá-la em futuros nichos.

### Etapa 1 — Fazer agora (aceitam CPF, sem mínimo alto de seguidores)
1. **Mercado Livre (Programa de Afiliados):**
   - Acesse com sua conta Mercado Livre / Mercado Pago (CPF válido) e perfil de afiliado `zebuscador`.
   - Cadastre o Instagram (`@zebuscadorcasa`, conta profissional *Creator*) e o canal do Telegram.
   - *Atenção:* não existe API oficial de afiliados no ML. Gere os links direto no painel oficial e cadastre no sistema com `add-offer`.
2. **Shopee (Programa de Afiliados):**
   - Use conta Shopee com CPF e dados fiscais (PIS/NIT/PASEP) + conta bancária (perfil `zebuscador`).
   - Informe seus perfis públicos (`@zebuscadorcasa` no Instagram/TikTok e Telegram).
3. **Influenciador Magalu:**
   - Cadastro gratuito com CPF no portal de parceiros/influenciadores Magalu.
   - Crie sua vitrine `zebuscador` e use os links gerados no comparador.

### Etapa 2 — Fazer após ~10 comparativos publicados
4. **Amazon Associados:**
   - Mais exigente na aprovação: informe a URL pública do seu site comparador (já com ~10 produtos comparados e conteúdo atualizado) e suas redes ativas (`@zebuscadorcasa` / conta-mãe `zebuscador`).
   - Regra obrigatória: realizar **3 vendas qualificadas nos primeiros 180 dias** para aprovação definitiva.

---

## 4. Configurar Bot do Telegram (Grátis)

1. No Telegram, abra conversa com **`@BotFather`**.
2. Envie `/newbot`, dê um nome (ex.: `Zé Buscador Casa Bot`) e um username terminado em `bot` (ex.: `zebuscadorcasabot`).
3. Copie o **token** gerado e cole em `.env` na variável `TELEGRAM_BOT_TOKEN`.
4. Adicione o bot como **Administrador** no canal `@zebuscadorcasa` (com permissão de postar mensagens e fotos).
5. Teste primeiro com `--dry-run` antes de usar `--send`.

---

## 5. Publicar o Site Comparador de Graça (`site/`)

A pasta `site/` contém HTML, CSS e JS estáticos + os dados em `site/data/ofertas.json` e `site/data/ofertas.js`.

### Opção A — GitHub Pages (R$ 0)
1. Crie um repositório público no GitHub (ex.: `zebuscadorcasa.github.io` ou `ze-buscador-casa`).
2. Envie o conteúdo da pasta `site/` (ou configure o Pages para servir a pasta `/site` na branch `main`).
3. Sempre que atualizar preços e rodar `build-site`, faça `git add site/data && git commit -m "Atualiza ofertas" && git push`.

### Opção B — Cloudflare Pages (R$ 0)
1. Conecte o repositório no dashboard da Cloudflare Pages.
2. Deixe **Build command** vazio e **Build output directory** como `site`.
3. Todo `git push` publica automaticamente em segundos.
