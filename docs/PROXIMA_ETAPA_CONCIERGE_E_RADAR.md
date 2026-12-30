# Próxima Etapa — Bot Concierge de Pedidos & Radar de Mais Vendidos (`@zebuscadorcasa`)

> Documento de planejamento e referência de ideias discutidas para evolução do **Zé Buscador Casa (`@zebuscadorcasa`)**, mantendo a operação enxuta (custo **R$ 0**), respeito às regras dos programas de afiliados e aderência à **regra de verdade histórica** (média e mínima histórica apenas após 2+ dias distintos no SQLite).

---

## 1. Decisões Arquiteturais & Limites dos Marketplaces

### Por que evitar automação do Chrome local simulando mouse/teclado
Embora tecnicamente possível (via Playwright/CDP ou RPA simulando cursor e cliques), usar o Chrome local logado para varrer marketplaces e gerar links traz quatro problemas críticos:

1. **Risco de bloqueio ou banimento de conta/CPF de afiliado:** anti-bots modernos analisam *fingerprint*, padrão de navegação, frequência de requisições, IP residencial repetido e sessão logada — não apenas movimento do mouse. Como o CPF fica vinculado ao programa (especialmente no Mercado Livre), perder a conta compromete toda a operação.
2. **Gargalo da geração oficial de link de afiliado:** encontrar o produto sem gerar o link oficial (`meli.la`, vitrine Magalu) não gera comissão. Automatizar cliques dentro do painel logado do ML ou Magalu viola os termos dos programas e já foi vetado nas diretrizes do projeto (`brand/GUIA_MARCA.md`).
3. **Experiência quebradiça para o inscrito:** popups, expiração de login, CAPTCHAs e mudanças de layout travam o fluxo e deixam o usuário esperando sem resposta.
4. **Concorrência e dependência de PC ligado:** múltiplos pedidos simultâneos disputam o controle da máquina local, e o serviço para sempre que o computador é desligado.

### Capacidades oficiais por Marketplace

| Marketplace | Descoberta / Busca / Mais Vendidos | Geração de Link de Afiliado | Estratégia Adotada |
| :--- | :--- | :--- | :--- |
| **Shopee** | **Open API oficial (GraphQL)** — busca por palavra-chave, mais vendidos, maior comissão e ofertas/cupons. | **Automática via API** (gera shortlink de afiliado direto). | 100% automático e oficial após liberação das credenciais (`SHOPEE_APP_ID` / `SHOPEE_APP_SECRET`). |
| **Mercado Livre** | **API oficial de Developers (OAuth gratuito)** — endpoints `/trends/MLB/<cat>`, `/highlights/MLB/category/<id>` e busca. | **Manual no painel oficial** (`meli.la`), conforme regra do programa. | API oficial para garimpo de tendências/preços + geração manual rápida do `meli.la` na curadoria. |
| **Magalu** | Sem API pública para influenciador buscar catálogo. | **Manual na vitrine** `magazinezebuscador`. | Curadoria humana e cadastro assistido para compor comparativos. |
| **Amazon (Etapa 2)** | **PA-API / Creators API oficial** (após aprovação e 3 vendas qualificadas em 180 dias). | **Automática via API oficial**. | Integrar após atingir ~10 comparativos publicados e aprovação definitiva. |

### Comparativo de Canais para Pedidos dos Inscritos

- **Telegram (canal principal recomendado):** bot gratuito, sem cobrança por mensagem, sem limite de janela de 24h, suporte nativo a botões clicáveis (`inline_keyboard`), cards PNG e links diretos.
- **Site Comparador (`zebuscador.github.io/zebuscadorcasa`):** funciona como vitrine com botão *"Não achou o que procura? Peça pro Zé buscar"* apontando via deep link direto para o bot do Telegram.
- **Instagram (DM / Comentários):** usar como **ponte de topo de funil** (ex.: automação oficial Meta/ManyChat para comentário -> DM -> link do Telegram/site), já que a Meta restringe respostas após 24h sem interação.
- **WhatsApp:** evitar automações não-oficiais pelo risco de banimento do número; a API oficial gera custo fora da janela de 24h.

---

## 2. Pipeline 1 — Bot Concierge (Pedidos dos Inscritos sob Demanda)

**Objetivo:** entregar resposta imediata e útil ao inscrito (sem deixá-lo no vácuo) combinada com curadoria humana rápida para fechar o comparativo multi-loja com links de afiliado 100% oficiais.

### Fluxo ponta a ponta

```text
[Canal / Site / Bio IG]
  "Peça uma busca pro Zé" (deep link t.me/<bot>?start=pedir)
           │
           ▼
[1. Bot recebe o pedido no privado do inscrito]
  Ex: "Micro-ondas Brastemp 32L inox"
  + botão rápido: "Comprar agora" ou "Posso esperar baixar"
           │
           ▼
[2. Busca Instantânea (0–3s, 100% automática e oficial)]
  ├── SQLite (produtos + ofertas já cadastrados)
  ├── SQLite (cupons ativos compatíveis hoje)
  └── Shopee Open API (busca ao vivo + shortlink afiliado automático)
           │
     ┌─────┴──────────────────────────┐
     ▼                                ▼
[Já temos comparativo?]        [Faltam lojas (ML/Magalu)]
  Entrega card + links na       Entrega já o que achou (Shopee + cupom)
  hora e pergunta se era        + cria registro em `pedidos_inscritos`
  esse modelo exato             + avisa: "Vou comparar nas outras lojas
                                  e te chamo aqui!"
                                      │
                                      ▼
                            [3. Fila VIP no seu Telegram Admin]
                              Agrupa pedidos iguais ("3 pessoas
                              pediram Brastemp 32L" = prioridade)
                                      │
                                      ▼
                            [4. Você fecha o comparativo (2 min)]
                              Gera links oficiais (meli.la / Magalu)
                              e envia pro bot marcando o pedido #14
                                      │
                                      ▼
                            [5. Entrega + Efeito Volante]
                              ├── Envia card + links no privado de quem pediu
                              ├── Atualiza o site comparador
                              ├── Pergunta se quer postar no canal ("Pedido de inscrito")
                              └── Se marcou "esperar baixar", vira alerta automático
                                  no `price_updater.py` diário!
```

### Detalhamento das Etapas e Regras Operacionais

1. **Entrada com intenção declarada:** o inscrito informa o produto e escolhe entre **"Comprar agora"** (urgência -> prioridade alta na fila) ou **"Posso esperar baixar"** (intenção futura -> gera alerta automático de queda de preço).
2. **Busca instantânea (0–3s):** consulta produtos/ofertas já presentes no SQLite, cruza com cupons ativos do dia (`coupon_parser.py`) e dispara busca ao vivo na **Shopee Open API** já devolvendo link afiliado válido.
3. **Fila VIP agrupada no Telegram Admin:** pedidos semelhantes são consolidados em um único item com contador de interessados (ex.: `3 inscritos pediram Brastemp 32L`) para maximizar o retorno do tempo de curadoria.
4. **Fechamento humano rápido:** ao enviar os links oficiais faltantes (`meli.la` / Magalu) referenciando o ID do pedido, o sistema conclui o comparativo e dispara a entrega.
5. **Entrega + Efeito Volante:**
   - Notifica no privado todos os inscritos que pediram aquele modelo.
   - Atualiza o site comparador (`build_site.py` / `--push`).
   - Oferece publicação no canal/redes com gancho social (*"Um inscrito pediu esse modelo e achamos R$ X de diferença!"*).
   - Para quem marcou *"Posso esperar baixar"*, o `price_updater.py` passa a notificar automaticamente no privado quando detectar queda real de preço.

### Considerações Técnicas

- **Separação Admin vs. Inscrito:**
  - *Opção simples:* manter um único bot separando permissões via `TELEGRAM_ADMIN_USER_ID` (admin vê comandos de gestão; demais IDs veem apenas o fluxo de busca/pedido).
  - *Opção isolada (mais segura ao escalar):* criar um segundo bot exclusivo para o público compartilhando o mesmo banco SQLite.
- **Trava anti-spam:** limitar a **2 pedidos abertos por inscrito por dia** para evitar abuso e acúmulo na fila.
- **Disponibilidade 24/7 (custo R$ 0):** iniciar rodando localmente enquanto valida demanda (o Telegram retém mensagens na fila e entrega ao ligar o bot) e, ao ganhar tração, migrar o processo do bot para uma VM gratuita (ex.: Oracle Cloud Always Free) ou arquitetura de webhook serverless.

---

## 3. Pipeline 2 — Radar Diário de "Mais Vendidos" (Garimpo Proativo)

**Objetivo:** descobrir oportunidades reais além dos grupos de cupons, construindo histórico diário dos campeões de venda do nicho **antes** mesmo de publicá-los.

### Fluxo ponta a ponta

```text
[Agendador 1x/dia — ex: 07h30]
           │
           ▼
[1. Coleta Oficial de Candidatos (APIs autorizadas)]
  ├── Shopee Open API (`productOfferV2`)
  │     → Top mais vendidos + maior comissão nas palavras-chave de Casa/Cozinha
  ├── Mercado Livre API Oficial (OAuth gratuito Developers)
  │     → `/trends/MLB/<cat>` (buscas em alta)
  │     → `/highlights/MLB/category/<id>` (Top 20 mais vendidos por categoria)
  ├── Pedidos pendentes dos inscritos (demanda real!)
  └── Cupons ativos no SQLite (`coupon_parser.py`)
           │
           ▼
[2. Normalização & Matching por Modelo/SKU]
  Extrai Marca + Código do modelo (ex: "Mondial AFN-40-BI", "Electrolux STK15")
  Agrupa o mesmo produto entre lojas e grava snapshot em `historico_radar`
  (constrói histórico de preço ANTES mesmo de você publicar o produto!)
           │
           ▼
[3. Filtro de Qualidade + Radar Score (0–100)]
  Descarta anúncios sem modelo claro, nota baixa ou vendedor suspeito.
  Pontua por:
    • Queda real vs. histórico do próprio radar (2+ dias)
    • Diferença de preço (spread) entre lojas
    • Cupom ativo aplicável hoje (bônus!)
    • Sinal de demanda (Top Mais Vendidos ou pedido por inscritos)
           │
           ▼
[4. Boletim Diário no seu Telegram Admin — ex: 08h30]
  Entrega só o TOP 5 do dia (zero ruído) com links diretos:
    "1. Air Fryer Mondial AFN-40-BI (Score 88)
     • ML Loja Oficial: R$ 249 (-14% em 5 dias)
     • Shopee: R$ 279 (link afiliado já pronto!)
     • Cupom compatível: CASA15"
           │
           ▼
[5. Curadoria Humana Rápida (5–10 min/dia)]
  Você escolhe os 2–3 melhores, abre no navegador normal,
  gera o `meli.la` / link Magalu oficial, manda no bot →
  Cards + Site + Telegram publicados com 1 clique.
```

### Detalhamento dos Estágios

1. **Coleta oficial multi-fonte:** combina ofertas da Shopee Open API (`productOfferV2`), tendências (`/trends/MLB/<cat>`) e mais vendidos (`/highlights/MLB/category/<id>`) da API oficial do ML, além dos pedidos abertos de inscritos e cupons ativos do dia.
2. **Normalização e Matching por Modelo/SKU:** no nicho de Casa, Cozinha & Eletroportáteis, a maioria dos campeões de venda possui código de modelo único (`AFN-40-BI`, `BMS45`, `STK15`, `WAP-GTR`, `PE-38`). Extrair **Marca + Código do Modelo** permite cruzar ofertas entre ML, Shopee (e futuramente Amazon) com precisão e gravar snapshots diários em `historico_radar`.
   - **Ganho direto na regra de verdade histórica:** ao monitorar os Top 50–150 modelos continuamente no `historico_radar`, quando uma oportunidade surgir, o sistema já terá 2+ dias reais de histórico acumulado.
3. **Filtro de qualidade e Radar Score (0–100):** descarta anúncios genéricos/sem modelo identificável, nota baixa ou vendedores duvidosos; reaproveita a lógica do `scoring.py` combinando queda real no radar, spread entre lojas, bônus de cupom ativo e sinal de demanda.
4. **Boletim diário enxuto (Top 5):** evita fadiga de informação entregando apenas os 5 melhores candidatos às 08h30 no Telegram Admin, já com preço comparado, variação histórica, cupom aplicável e shortlink da Shopee pronto.
5. **Curadoria humana rápida (5–10 min/dia):** você valida os 2 ou 3 melhores, gera os links oficiais (`meli.la` / Magalu) no navegador normal e finaliza a publicação pelo bot com 1 clique.

---

## 4. Sinergia entre os Pipelines (Ciclo Completo)

1. O **Radar de Mais Vendidos** mantém um banco vivo de ~50 a 150 produtos campeões do nicho com histórico diário.
2. Quando um inscrito pede um produto no **Bot Concierge**, há alta probabilidade de o modelo já estar no radar (com comparativo e histórico prontos), reduzindo o tempo de resposta.
3. Quando um inscrito pede um item que ainda **não** estava no radar, o pedido alimenta automaticamente a lista monitorada dos dias seguintes — transformando demanda individual em inteligência contínua para o canal.

---

## 5. Ordem Sugerida de Implementação na Próxima Etapa

> **Atualização estratégica (30/12/2026):** o item 1 (**Shopee Open API**) já está **concluído e ativo**. Além disso, a análise mercadológica registrada em [ESTRATEGIA_VENDAS_E_MERCADO.md](ESTRATEGIA_VENDAS_E_MERCADO.md) recomenda **inverter a ordem dos pipelines**: implementar primeiro o **Pipeline 2 — Radar Diário de Mais Vendidos** (que já acumula histórico real de preços dos Top 100 modelos em background mesmo com audiência inicial) e deixar o **Pipeline 1 — Bot Concierge** para depois, quando o volume orgânico de pedidos justificar infraestrutura 24/7 (enquanto isso, testar demanda via enquete/caixinha semanal *"Zé, procura pra mim!"*).

1. ~~**Ativar Shopee Open API** no `.env` (`SHOPEE_APP_ID`, `SHOPEE_APP_SECRET`) e validar buscas + geração automática de shortlinks com `check-shopee`.~~ *(Concluído.)*
2. **Estender o SQLite (`db.py`)** com `historico_radar` (prioridade) e, posteriormente, `pedidos_inscritos` (status, urgência `agora`/`esperar`, `chat_id` do inscrito, limite diário).
3. **Criar módulo de Radar Diário (`radar.py`) — prioridade:** integração OAuth gratuita da API oficial do Mercado Livre (`/trends` e `/highlights`) + Shopee `productOfferV2` + normalizador Marca/Modelo + boletim Top 5 diário no Telegram Admin.
4. **Implementar modo inscrito no bot (`telegram_bot.py`) — após tração:** deep link `?start=pedir`, busca instantânea (SQLite + cupons + Shopee API), trava anti-spam e fila VIP agrupada no chat Admin + alertas de queda no `price_updater.py`.
5. **Hospedagem 24/7 custo R$ 0** (quando o volume de pedidos de inscritos justificar manter o bot online fora do horário do PC local).
