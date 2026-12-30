# Estratégia de Vendas, Mercado e Roadmap Comercial — Zé Buscador Casa (`@zebuscadorcasa`)

> **Atualizado em:** 30/12/2026
> **Propósito:** consolidar o diagnóstico realista do mercado brasileiro de afiliados (2026 → 2027), o *unit economics* do projeto, a arquitetura comercial do funil, o uso tático de cada marketplace, a estratégia 80/20 de cupons, a rotina diária de curadoria e o roadmap priorizado de crescimento.

---

## 1. Panorama do Mercado Brasileiro (2026 → 2027)

O mercado brasileiro de afiliados entrou em uma fase de **alta maturidade, escala bilionária e compressão de margens**:

- **Escala do e-commerce de apoio:** varejo digital brasileiro na faixa de **R$ 235 a R$ 258 bilhões/ano**, com os programas de afiliados atuando como canal central de *social commerce* (Mercado Livre com expansão anual acima de 300% na base de afiliados/criadores, Shopee liderando volume por descoberta, Amazon forte em intenção de busca/Prime e avanço do TikTok Shop Brasil).
- **Fadiga de "grupos metralhadora":** grupos de WhatsApp/Telegram que disparam 150–300 links automáticos por dia sofrem com silenciamento em massa (*mute*) e taxas de clique baixas. A audiência migrou para **curadoria confiável (poucos alertas reais/dia)** e **marcas/criadores com identidade clara**.
- **Fim dos subsídios altos nas comissões base:**
  - **Mercado Livre (mudança com vigência em 11/01/2027):** na janela padrão de **24 horas**, o teto de venda direta cai de **12% → 8%** em *Casa, Bebês e Brinquedos* (Moda/Beleza cai de 16% → 8%; Tecnologia permanece em 5%). Há também uma janela opcional de **7 dias**, porém reduzindo os tetos para **6%** (Casa/Geral) e **3%** (Tech).
    - **Decisão adotada:** **manter a janela de 24h (8%)** nos canais de cupom/alerta, onde a maioria das compras acontece no mesmo dia. A janela de 7 dias só compensa se as vendas do 2º ao 7º dia superarem em mais de 1/3 (33%) o volume das primeiras 24h.
  - **Shopee:** links externos (WhatsApp, Telegram, site, Instagram) mantêm **base de 3%** somada à **Comissão Extra patrocinada por lojistas** (podendo atingir **14%–25%+** combinada, respeitando teto em R$ por pedido) e **cookie de 7 dias**.
    - **Alerta fiscal PJ (2026+):** quem opera como Pessoa Jurídica (CNPJ) na Shopee precisa emitir uma NFS-e mensal para a Shopee (comissão padrão) e **notas fiscais individuais contra o CNPJ de cada vendedor/marca** que pagou Comissão Extra. Para operação inicial em CPF, acompanhar de perto antes de migrar para PJ.

### Comparativo Realista dos 5 Perfis de Afiliados no Brasil

| Perfil | Modelo / Plataformas | Comissão Típica | Faturamento Realista (Mediana vs. Top) | Risco & Barreira |
| :--- | :--- | :--- | :--- | :--- |
| **1. Árbitro de Tráfego Pago** | Compra anúncios (Meta/Google/TikTok) direto para infoprodutos, nutracêuticos, finanças ou iGaming regulamentado | 40%–80% (digital) ou CPA fixo (R$ 100–R$ 500+) | Maior teto bruto (R$ 50 mil a R$ 500 mil+/mês no topo), margem líquida **15%–30%** | **Altíssimo risco:** exige caixa alto, bloqueios constantes e risco real de prejuízo |
| **2. Autoridade / Creator Especialista** | YouTube, IG e newsletter em nicho forte vendendo infoprodutos + físicos + *publis* | 30%–60% (digital) + 5%–10% (físico) + cachê | Maior lucro líquido sustentável (R$ 20 mil a R$ 200 mil+/mês consolidados) | 6–18 meses construindo audiência e produção autoral contínua |
| **3. Hubs / Comunidades de Ofertas e Comparação** | Grupos WhatsApp/Telegram + site/app + alertas de queda (estilo Pelando/Promobit vertical) | 5%–15% no varejo + vitrines patrocinadas | Iniciantes: R$ 300–R$ 2.500/mês; médios/grandes: **R$ 15 mil a R$ 150 mil+/mês** | Jogo de **volume, retenção e automação** (R$ 8–R$ 40 por venda) |
| **4. Afiliado SaaS / B2B Recorrente** | Conteúdo técnico/SEO indicando softwares, CRM, ERP, hospedagem e IA | **20%–40% recorrente** mensal | **R$ 10 mil a R$ 80 mil+/mês** previsíveis ("bola de neve") | Público menor; exige SEO forte e tutoriais densos |
| **5. "Achadinhos" Virais** | Vídeos curtos de impulso (R$ 20–R$ 90) na Shopee e TikTok Shop | 6%–15% (+ Comissão Extra) | Extrema desigualdade: ~90% ganham < R$ 1.000/mês; virais diários fazem **R$ 5 mil–R$ 40 mil/mês** | Alta dependência do algoritmo diário |

**Posicionamento do `Zé Buscador Casa`:** híbrido de **Hub Vertical Curado + Micro-Comparador com Histórico + Creator Virtual de Nicho** — custo fixo **R$ 0**, margem líquida próxima de 100%, risco zero de caixa em anúncios e construção de ativo próprio (audiência + histórico + SEO futuro).

---

## 2. Diagnóstico Mercadológico Realista & Simulação de Faturamento

### Fotografia do Catálogo Atual (`data/ofertas.db` em 30/12/2026)
- **19 produtos reais** cadastrados (ticket médio das ofertas cadastradas: **~R$ 333 no Mercado Livre** e **~R$ 360 na Shopee** — 5× a 10× acima de canais de "achadinhos" de R$ 25).
- **15 cupons exclusivos ativos prontos** com link pessoal de afiliado validado (`0` pendentes).
- **2 campanhas de loja ativas**.
- **1.554 itens elegíveis capturados** via extensão Chrome (`curadoria_itens`), com **199 aprovados** pela curadoria IA (Gemini).
- **100% das ofertas ativas hoje estão concentradas em Mercado Livre e Shopee** (Magalu e Amazon ainda sem ofertas ativas).

### Pontos Fortes Competitivos
1. **Back-office profissional a custo R$ 0:** bot Telegram ChatOps, Painel Web Local (`FastAPI` + `admin/`), extensão Chrome Manifest V3 + Gemini (`src/curation_ai.py`), integração oficial com Shopee Open API e cards PNG HD (`2400×1350`).
2. **Confiança e compliance:** trava anti-`bit.ly`/links genéricos, regra de verdade histórica (média/mínima só com 2+ dias distintos e queda real, sem falso positivo), cálculo de cupom sem sobrescrever preço base e `#publi` no início + selo nativo de IA.
3. ***Unit economics* favorável:** uma venda de eletro/ferramenta de R$ 480–R$ 580 rende R$ 38–R$ 65 de comissão (equivalente a dezenas de itens baratos) + vendas indiretas no carrinho.
4. **Identidade escalável:** personagem **Zé Buscador** elimina a barreira de aparecer em vídeo e permite expansão futura para subnichos (*Ferramentas*, *Iluminação & Casa Inteligente*, *Tecnologia*).

### Gargalos Críticos Identificados
1. **Desequilíbrio Engenharia × Distribuição:** automação muito madura para um catálogo inicial de 19 produtos e audiência embrionária. Adotar a **Regra 70/30** (70% distribuição/conteúdo e captação de membros; 30% curadoria e ajustes de código).
2. **Site comparador invisível para o Google (SEO zero hoje):** SPA estática em URL única no GitHub Pages, sem páginas individuais por produto (`/p/<slug>/`), sem `Schema.org/Product` / `AggregateOffer` (`JSON-LD`), sem `sitemap.xml` e sem domínio próprio (`.com.br`).
3. **Cegueira de conversão:** site sem analytics de cliques/cópias e `src/shopee_api.py` usando `subIds: ["zebuscadorcasa"]` estático sem consulta ao `conversionReport` da API.
4. **Concentração em 2 lojas:** sem ofertas ativas de Magalu e ainda sem solicitação da **Amazon Associados** (8% fixo em Casa/Cozinha/Ferramentas + alta conversão Prime).
5. **WhatsApp Canal vs. Comunidade (Grupo de Avisos):** o **Canal do WhatsApp** atual (`whatsapp.com/channel/...`, aba *Atualizações*) oferece excelente privacidade e histórico de 30 dias, mas notificações vêm silenciadas por padrão. Avaliar/combinar com **Comunidade do WhatsApp (Grupo de Avisos silenciado na aba principal de Conversas)**, que costuma entregar cliques diários significativamente maiores para o público de Casa (28–55 anos).

### Simulação Realista de Faturamento
Premissas conservadoras pós-jan/2027: cesta efetiva **R$ 180–R$ 240** (mix de itens R$ 50–R$ 80 com eletros R$ 300–R$ 600 + carrinho indireto), comissão média **~8%–9%** (**~R$ 16–R$ 21 por pedido convertido**).

| Fase | Base Retida Ativa (WhatsApp + Telegram + Site) | Cliques Qualificados/Dia | Conversão Estimada | Pedidos/Mês | Receita Líquida Estimada |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Validação (Mês 1–3)** | 300 – 1.000 membros | 25 – 70 cliques/dia | ~3,5% | 26 – 75 | **R$ 450 a R$ 1.500 / mês** |
| **Tração (Mês 4–8)** | 3.000 – 8.000 membros + SEO inicial | 180 – 450 cliques/dia | ~4,0% | 215 – 540 | **R$ 3.500 a R$ 10.500 / mês** |
| **Escala / Multi-Nicho (Mês 9–18)** | 15.000 – 40.000+ membros + SEO | 900 – 2.200 cliques/dia | ~4,5% | 1.200 – 3.000 | **R$ 20.000 a R$ 55.000+ / mês** |

- **Sazonalidade:** em **Dia das Mães (maio)**, **Prime Day (julho)** e **Black Friday (novembro)**, operações de Casa & Eletros costumam faturar **2,5× a 4×** a média mensal.

---

## 3. Arquitetura Comercial: Funil em 3 Camadas e Mix 50 / 35 / 15

### Funil em 3 Camadas
1. **Topo (Descoberta — Instagram Reels, TikTok, YouTube Shorts e Shopee Vídeo):** vídeos curtos híbridos do Zé Buscador (*"Achado do Galpão"* + foto/card real do produto). Usar CTA de comentário em vídeos de produto específico (ex.: *"Comenta `GALPÃO` que eu mando o link"* — responder manualmente no início antes de avaliar automações como ManyChat) para aumentar entrega orgânica e puxar membros para os grupos.
2. **Meio (Retenção e Recorrência — WhatsApp + Telegram espelhados):** **4 a 5 posts muito bem filtrados por dia** (alerta curado, zero enxurrada). É onde a recorrência de cliques e comissões realmente acontece.
3. **Fundo (Conversão — Site Comparador + Checkout):** hub da bio e vitrine de confiança (`zebuscador.github.io/zebuscadorcasa/`), reunindo comparativos, campanhas e **Cupons Exclusivos Zé Buscador**.

> **Ordem de execução validada:** consolidar primeiro a rotina diária nos grupos (engrenagem de baixo) e, assim que o ritmo estiver sustentável, acelerar a produção nas redes sociais (topo do funil).

### Mix de Ofertas (Regra 50 / 35 / 15)
- **50% — Iscas de Alto Giro / Impulso (R$ 30 a R$ 150):** potes herméticos, mop giratório, mini processador, chaleira elétrica, organizadores, escorredor. Priorizar **Shopee com Comissão Extra** para volume diário e ativação de cookie de 7 dias.
- **35% — Campeões de Ticket Médio (R$ 180 a R$ 700):** Air Fryer, lavadoras/extratoras/aspiradores WAP, parafusadeiras, cafeteiras, panelas. Destaque para **cupom exclusivo do Mercado Livre** ou **comparativo de 2+ lojas com diferença inquestionável** (≥ 15% ou ≥ R$ 40).
- **15% — Campanhas de Loja + Relâmpagos (*Isca + Vitrine*):** `/loja` combinada com 2–3 campeões da marca, concentrando força em **Payday** (dias 1–10 e 15–20 do mês) e **datas duplas da Shopee** (01/01, 02/02, 03/03…).

---

## 4. Ferramentas por Marketplace & Integrações Sociais (Agora vs. Fase 2)

### Usar Agora (Gera Venda desde o Dia 1)

| Plataforma | Recursos Prioritários | Estratégia para o `@zebuscadorcasa` |
| :--- | :--- | :--- |
| **Mercado Livre** | Cupons exclusivos de afiliado, Minha Página (Listas), janela de **24h (8%)** | Motor de ticket médio/alto. Usar extensão Chrome (`extensao_curadoria/`) + Curadoria IA para selecionar campeões dentro dos cupons. Manter janela de 24h após 11/01/2027. |
| **Shopee** | Open API (base 3% + **Comissão Extra**), `shopOfferV2`, `shopeeOfferV2`, **Shopee Vídeo** | Priorizar empate pró-Shopee quando houver Comissão Extra (14%–22%+). Reaproveitar vídeos verticais do Zé no **Shopee Vídeo** (aceita afiliado sem exigir 1.000 seguidores; taxa-base direta 1,5% + Comissão Extra; sobe Nível de Criador). |
| **Magalu** | Vitrine `magazinezebuscador` + links diretos | Comissões progressivas de **8%–12%** em Casa/Eletroportáteis (Iniciante → Diamante; marketplace 3P cai para 2%–4%). Usar onde vencer no preço final ou no **Retira em Loja**. |
| **Amazon (Destravar Agora)** | Amazon Associados (Etapa 2 já atingida: 19 produtos + site no ar) | **8% fixos** em Casa/Cozinha/Eletrodomésticos/Ferramentas + alta conversão Prime. Fecha o comparativo de 3 lojas (20/20 pts de cobertura em `src/scoring.py`). Regra: 3 vendas qualificadas em 180 dias. |

### Mirar na Fase 2 (Exige Base Mínima de Seguidores)
- **TikTok Shop Afiliado:** aceita CPF, paga **5% a 30%** com sacolinha nativa; exige **1.000 seguidores** + verificação de identidade (18+, CPF).
- **YouTube Shopping Afiliados:** integra Mercado Livre e Shopee nativamente em vídeos, **Shorts** e Lives; exige **YPP (monetizado) + 5.000 inscritos** no Brasil (repostar os vídeos verticais no Shorts vai acumulando inscritos).
- **Mercado Livre Clips / Criadores:** campanhas pagas por visualização costumam exigir **10.000+ seguidores**.

---

## 5. Estratégia 80/20 para Cupons de Lista Mista do Mercado Livre & UX de Publicação

No Mercado Livre, os links de cupom de afiliado frequentemente apontam para uma **lista enorme com várias categorias misturadas**. A estratégia adotada evita tanto perder o cookie de quem não quer o item anunciado quanto poluir o grupo:

### Regra 80/20
- **80%–85% dos posts de cupom — Produto individual curado no nicho + link secundário de escape:**
  - Foto, preço cheio riscado, preço final com cupom e `meli.la` direto do produto (conversão 3×–5× maior que lista solta).
  - **Automação implementada (30/12/2026):** sempre que o cupom aplicado já tiver link pessoal validado na tabela `cupons`, `src/db.py`, `src/content_gen.py` e `src/telegram_publisher.py` adicionam automaticamente a linha e o botão inline secundário **`🎟 Ver outros produtos deste cupom`**, plantando o cookie de 24h também em quem prefere testar o cupom em outro item — sem gastar uma notificação extra.
- **15%–20% — Postar o link da lista "puro" apenas em 3 cenários:**
  1. **Cupom 100% de marca/categoria do nicho** (ex.: `AVANT20OFF`, WAP, Mundial, Cozinha).
  2. **Cupom relâmpago acima da curva** (ex.: `30%–35% OFF` com teto de R$ 500 — no máx. 1 alerta isolado/dia, explicando com transparência que a lista mistura categorias mas traz itens de Casa no meio).
  3. **1 "Plantão de Cupons" consolidado** (máx. 1×/dia ou 2–3×/semana), filtrando apenas os **3–4 melhores códigos ativos** em vez de despejar 12–15 códigos quase idênticos.

### Truque do Filtro de Categoria no ML
Antes de gerar o `meli.la` da lista de cupom no portal de afiliados, testar clicar nas categorias laterais (*Casa, Móveis e Decoração*, *Eletrodomésticos*, *Ferramentas*). Quando o ML mantiver o cupom + a categoria na URL (confirmar abrindo em aba anônima), gera-se uma **vitrine exclusiva de Casa com cupom aplicado**.

### Padrão Visual e Cópia no Telegram vs. WhatsApp
- **Identidade unificada `Cupom Exclusivo`:** selo `CUPOM EXCLUSIVO` no Card PNG (`2400×1350`), títulos no Telegram/WhatsApp e seção **`Cupons Exclusivos Zé Buscador`** em CSS puro no site comparador.
- **Anti-preview aleatório no WhatsApp:** sempre anexar o **Card PNG de Cupom** gerado pelo bot/painel ao postar cupons do ML — impede o WhatsApp de puxar a foto de um 1º produto aleatório da lista do `meli.la`.
- **Técnica das 2 mensagens no WhatsApp:** diferente do Telegram (onde `<code>CODIGO</code>` copia em 1 toque), o WhatsApp não torna códigos clicáveis para cópia isolada. Por isso o Painel Web Local inclui o botão **`🔑 Copiar só o código`** para enviar o código sozinho numa 2ª mensagem logo abaixo do post principal.

---

## 6. Rotina Diária, "Filtro da Lupa" e Métricas Semanais

### Grade Diária (aba `📅 Rotina do Dia` do Painel Web Local)
Meta sustentável: **4 a 5 posts/dia** (30–45 min/dia):
1. **08h30 – 09h30 (Manhã):** rodar `/ciclo` (atualizar preços + site), revisar cupons pendentes e postar 1 isca barata da Shopee (Comissão Extra) + cupom novo do dia.
2. **12h00 – 13h30 (Almoço — pico de celular):** 1 comparativo forte (2+ lojas, diferença ≥ 15% ou ≥ R$ 40) ou campeão ML com cupom exclusivo aplicado.
3. **16h00 – 17h00 (Tarde):** 1 campanha de loja (`/loja`, *Isca + Vitrine*), achado Magalu ou página de cupons Shopee em datas de pico.
4. **19h30 – 21h00 (Noite — fechamento de carrinho):** 1 oferta estrela de Casa/Cozinha + lembrete de urgência para cupons que vencem às 23h59.
5. **1×/semana (Sexta ou Domingo):** resumo **`/top`** (maiores economias da semana) + link do site comparador + carrossel *Plantão do Zé*.

### Checklist Rápido de Aprovação
- **Filtro da Lupa do Zé (20s):** 100% nicho Casa/Cozinha/Eletro; avaliação ≥ 4,6★ e vendedor/loja confiável; motivo claro para clicar agora; `#publi` no início + link pessoal validado (sem `bit.ly`) + lembrete de aplicar cupom no carrinho.
- **Regra dos 5 segundos antes de disparar:** abrir o link ao vivo na hora de postar para confirmar **preço atual, voltagem (`127V`/`220V` — registrar em `Obs.:`) e estoque**.

### 4 Métricas Semanais para Acompanhar
1. **Novos membros nos grupos** (WhatsApp + Telegram).
2. **Cliques por oferta** (painéis ML / Shopee / Magalu / Amazon).
3. **Comissão por clique (EPC) e por marketplace** (indica onde focar garimpo).
4. **Taxa de conversão por formato** (cupom 1 loja vs. comparativo 2+ lojas vs. campanha de loja).

---

## 7. Roadmap Priorizado (Pós-30/12/2026)

### Prioridade 1 — Curto Prazo (15–30 dias): Distribuição & Receita
1. **Regra 70/30 + vídeos curtos:** iniciar cadência de vídeos híbridos do Zé Buscador simultaneamente em **Instagram Reels, TikTok, YouTube Shorts e Shopee Vídeo**.
2. **WhatsApp:** avaliar abertura de **Comunidade com Grupo de Avisos silenciado** (aba principal de Conversas) como destino nº 1 ao lado do Canal existente; finalizar os 3 links na bio com rótulos orientados a benefício (`Grátis`).
3. **Pós-11/01/2027 (Mercado Livre):** manter **janela de 24h (8%)**; **solicitar já a Amazon Associados** (19 produtos reais já cadastrados); priorizar empate pró-Shopee com **Comissão Extra**.
4. **Telemetria mínima:**
   - Em `src/shopee_api.py`, passar `subIds` dinâmicos (`[canal, slug[:20], categoria]`) e consultar `conversionReport` para medir vendas reais por canal/produto.
   - No site (`site/`), adicionar analytics leve gratuito (Cloudflare Web Analytics / Microsoft Clarity / GA4) para cliques e cópias de cupom + botão **"Compartilhar no WhatsApp"** nos cards.

### Prioridade 2 — Médio Prazo (30–60 dias): SEO & Ativo Orgânico
5. **Domínio próprio (`zebuscador.com.br`):** apontar para GitHub Pages ou Cloudflare Pages (melhora SEO e aprovação em Amazon/Lomadee/Awin).
6. **Páginas estáticas por produto + `JSON-LD` + `sitemap.xml`:** estender `src/build_site.py` para gerar `/p/<slug>/index.html` com dados estruturados `Schema.org/Product` + `AggregateOffer`, além de deep link `?p=<slug>`.

### Prioridade 3 — Longo Prazo (60–120 dias): Inteligência & Escala
7. **Inverter ordem em [PROXIMA_ETAPA_CONCIERGE_E_RADAR.md](PROXIMA_ETAPA_CONCIERGE_E_RADAR.md):** construir o **Radar Diário de Mais Vendidos ANTES do Bot Concierge** (enquanto a audiência é inicial, o Radar já acumula histórico real dos Top 100 modelos em background; para testar demanda de pedidos, usar enquete/caixinha semanal *"Zé, procura pra mim!"*).
8. **Expansão multi-nicho:** após consolidar faturamento recorrente em *Casa & Cozinha*, replicar a estrutura (e reaproveitar `curadoria_itens` via `src/curation_ai.py`) para *Ferramentas & Reforma* ou *Iluminação & Casa Inteligente*.
