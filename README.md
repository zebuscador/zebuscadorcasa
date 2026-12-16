# Zé Buscador Casa (`@zebuscadorcasa`)

Operação enxuta e de custo **R$ 0** para garimpar ofertas reais e cupons, comparar preços entre marketplaces (**Mercado Livre, Shopee, Magalu e Amazon**), manter histórico de preços em SQLite, pontuar oportunidades (Score 0–100), gerar cards visuais/roteiros e publicar no **Telegram** (`@zebuscadorcasa`) e no **site comparador no ar**.

- **Site comparador público:** https://zebuscador.github.io/zebuscadorcasa/
- **Repositório GitHub:** https://github.com/zebuscador/zebuscadorcasa
- **Canal Telegram:** https://t.me/zebuscadorcasa
- **Guia completo da marca e decisões atuais:** [brand/GUIA_MARCA.md](brand/GUIA_MARCA.md)

---

## Estrutura do Projeto

- `src/` — módulos Python da operação e automação:
  - `config.py`, `db.py` — configuração, leitura de `.env` e banco SQLite (`produtos`, `ofertas`, `historico_precos`, `cupons`, `publicacoes`, `bot_state`)
  - `link_extractor.py` — resolve links curtos (`meli.la`, `s.shopee.com.br`, `onelink.me`) e extrai nome, preço (quando exposto), imagem e SKU
  - `scoring.py` — motor de Score 0–100 (Spread 45 + Cobertura 20 + Histórico multi-dia 25 + Atratividade 10)
  - `browser_researcher.py` — pesquisa assistida via Chrome/Edge local (`Playwright`) com respeito a bloqueios anti-bot
  - `coupon_parser.py` — parser de cupons encaminhados (Telegram ML/Shopee e WhatsApp Magalu) e mensagens rápidas de ofertas
  - `price_updater.py` — atualização diária de preços monitoráveis e gravação automática de histórico
  - `shopee_api.py` — cliente oficial plug-and-play da Shopee Affiliate Open API (GraphQL Brasil)
  - `card_gen.py`, `content_gen.py` — gera `card_telegram.png` (16:9 com foto do produto), `card_feed.png` (4:5), `card_story.png` (9:16), mensagens e roteiro de vídeo
  - `telegram_publisher.py`, `telegram_bot.py` — publicador no canal com botões inline e assistente privado (`@zebuscadorcasabot`) travado por `TELEGRAM_ADMIN_USER_ID`
  - `build_site.py`, `pipeline.py`, `cli.py` — exportação do site, ciclo diário completo (`run-cycle`) e CLI unificada
- `site/` — comparador estático (comparativos + seção **Cupons ativos do dia**) publicado automaticamente via `.github/workflows/pages.yml`
- `scripts/` — utilitários PowerShell (`iniciar_bot.ps1`, `instalar_agendamento.ps1`)
- `data/` — `seed_produtos.json` e arquivos locais ignorados no Git (`ofertas.db`, `pesquisas/`)
- `output/` — cards PNG e textos gerados por produto (ignorado no Git)
- `brand/` — guia de marca, identidade visual e histórico de decisões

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

### 1. Pelo Assistente Privado no Telegram (`@zebuscadorcasabot`)
Ligue o bot no terminal da pasta do projeto (recomendado no Windows sem alterar `ExecutionPolicy`):

```powershell
.venv\Scripts\python.exe -m src.cli bot
```

No chat privado do `@zebuscadorcasabot` (travado pelo `TELEGRAM_ADMIN_USER_ID` do `.env`):
- **Encaminhe ou cole mensagens de cupom** (ML, Shopee, WhatsApp Magalu) → salva automaticamente no SQLite.
- **Envie links juntos ou 1 por vez:** cole todas as lojas na mesma mensagem, ou use `/novo [categoria]` para mandar uma loja por vez e `/fechar` ao terminar, ou **Responda (Reply)** à prévia de um produto já salvo com outro link para juntar tudo no mesmo comparativo. Ao enviar um link do Mercado Livre ou Magalu sem Shopee, o bot já busca opções correspondentes na **Shopee Open API** para adicionar com **1 clique**.
- **Comandos no chat:** `/ajuda`, `/novo`, `/fechar`, `/cancelar`, `/cupons`, `/postar_cupons [ml|shopee|magalu]`, `/apagar_cupons`, `/produtos`, `/apagar`, `/atualizar`, `/shopee <busca>`, `/ciclo`, `/publicar <slug>`, `/meu_id`.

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
.venv\Scripts\python.exe -m src.cli shopee-search "air fryer mondial"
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
