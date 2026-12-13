# Zé Buscador Casa (`@zebuscadorcasa`)

Operação enxuta e de custo inicial **R$ 0** para garimpar ofertas reais, comparar preços entre marketplaces (**Mercado Livre, Shopee, Magalu e Amazon**), manter histórico de preços em SQLite, gerar cards visuais/roteiros e publicar no **Telegram** e no **site comparador estático**.

> Consulte [brand/GUIA_MARCA.md](brand/GUIA_MARCA.md) para bios prontas, paleta de cores, checklist dos programas de afiliados e configuração do `@BotFather`.

---

## Estrutura do Projeto

- `src/` — scripts Python da automação (`config.py`, `db.py`, `content_gen.py`, `card_gen.py`, `build_site.py`, `telegram_publisher.py`, `cli.py`)
- `data/` — `seed_produtos.json` (5 modelos de exemplo) e `ofertas.db` (banco SQLite local)
- `output/` — cards PNG (`card_feed.png`, `card_story.png`) e textos prontos por produto
- `site/` — vitrine comparadora estática (HTML/CSS/JS) para publicar grátis no GitHub Pages ou Cloudflare Pages
- `brand/` — guia de marca, bios e onboarding

---

## Configuração Inicial (Windows PowerShell)

```powershell
# 1. Criar ambiente virtual e instalar dependências (apenas na primeira vez)
python -m venv .venv
.venv\Scripts\pip.exe install -r requirements.txt

# 2. Copiar o arquivo de exemplo para configurar seu bot do Telegram (opcional)
Copy-Item .env.example .env

# 3. Inicializar o banco SQLite e carregar os 5 produtos de exemplo
.venv\Scripts\python.exe -m src.cli init
.venv\Scripts\python.exe -m src.cli seed
```

---

## Fluxo Diário de Operação

```powershell
# Listar comparativos salvos no banco
.venv\Scripts\python.exe -m src.cli list

# Cadastrar ou atualizar um produto real (marca automaticamente is_exemplo = 0)
.venv\Scripts\python.exe -m src.cli add-product `
  --id "airfryer-mondial-4l" `
  --nome "Fritadeira Air Fryer Mondial 4L AFN-40-BI" `
  --categoria "Cozinha & Eletroportáteis" `
  --marca "Mondial" `
  --destaque "Mais vendida" `
  --notas "Cesto antiaderente 4L 1500W"

# Registrar preço real e link oficial de afiliado para cada marketplace
.venv\Scripts\python.exe -m src.cli add-offer `
  --produto "airfryer-mondial-4l" `
  --marketplace "Mercado Livre" `
  --preco 249.90 `
  --preco-anterior 329.90 `
  --cupom "CASA10" `
  --frete "Frete grátis Full" `
  --link "https://mercadolivre.com/sec/SEU_LINK_REAL"

# Gerar cards PNG (4:5 e 9:16), mensagens e roteiro de vídeo em output/
.venv\Scripts\python.exe -m src.cli generate

# Atualizar os dados do site comparador em site/data/
.venv\Scripts\python.exe -m src.cli build-site

# Simular envio para o Telegram (modo seguro, não envia de verdade)
.venv\Scripts\python.exe -m src.cli publish-telegram --produto "airfryer-mondial-4l" --dry-run

# Enviar de fato para o Telegram (após configurar .env e usar ofertas reais)
.venv\Scripts\python.exe -m src.cli publish-telegram --produto "airfryer-mondial-4l" --send
```

Para gerar ou publicar um único produto específico no `generate`:

```powershell
.venv\Scripts\python.exe -m src.cli generate --produto "airfryer-mondial-4l"
```

---

## Visualizar o Site Comparador Localmente

Você pode abrir `site/index.html` diretamente no navegador ou servir localmente via Python:

```powershell
.venv\Scripts\python.exe -m http.server 8000 --directory site
```
Acesse `http://localhost:8000`.
