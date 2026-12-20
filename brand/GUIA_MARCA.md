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
- **Programas de Afiliados & Canais de Origem (Etapa 1 em andamento):**
  - **Mercado Livre:** e-mail principal atualizado para `zebuscador@gmail.com` e conectado ao Instagram Creator `@zebuscadorcasa`; URL social mantida como `jfelix` (suporte confirmou não ser alterável no mesmo CPF). Canal oficial de afiliados/cupons no Telegram monitorado (`-2098480505`).
  - **Shopee:** conta criada com `zebuscador@gmail.com` + **Shopee Affiliate Open API ATIVA e validada** no `.env` (`check-shopee`, `shopee-search`, `shopee-shortlink`, preço/foto automáticos via link, `/shopee` no bot e atualização diária no `run-cycle`); canais oficiais de nicho no Telegram adicionados.
  - **Magalu (Parceiro/Influenciador):** e-mail alterado para `zebuscador@gmail.com`, vitrine confirmada como `Zebuscador` (`https://www.magazinevoce.com.br/magazinezebuscador/`), bio ajustada e canal oficial de ofertas no WhatsApp adicionado.
  - **Amazon Associados (Etapa 2):** reservado para após ~10 comparativos reais e publicação do site comparador.
- **Operação & Automação (Fases 1, 2 e 3 + ChatOps concluídas — atualizado em 17/12/2026):**
  - **Bot privado travado e completo (`@zebuscadorcasabot`):** configurado no `.env` (`TELEGRAM_BOT_TOKEN` + `TELEGRAM_ADMIN_USER_ID`), administrador de `@zebuscadorcasa`, ligado via `scripts/iniciar_bot.bat` (atalho Windows). Inclui:
    - Cadastro rápido multi-loja ou 1 por vez (`/novo` → `/fechar` ou **Reply** à prévia) e exclusão em 1–2 toques (`/apagar`, `/apagar_cupons`, `/apagar_lojas`).
    - **Sugestão automática Shopee em 1 clique:** busca inteligente **Marca + SKU com espaço** (ex.: `wap wl 1800`), retry automático para `error [10000]: System Error`, link clicável `Ver oferta na Shopee` para conferir características, `/buscar_shopee [slug]` e logs no console do terminal e no chat do Telegram.
    - **Trava anti-`bit.ly` e conversão automática Shopee:** links genéricos de canais oficiais nunca vazam para o canal ou `site/data/` (`classify_affiliate_link` + sanitização no `build_site.py`); cupons do ML usam `/link_cupom CODIGO https://meli.la/...` e links da Shopee são convertidos automaticamente para o link curto pessoal via Open API.
    - **Campanhas de loja inteira / vitrine:** `/loja`, `/lojas`, `/editar_loja` (ou **Reply** na prévia da campanha) e `/apagar_lojas`, além de detecção automática de anúncios encaminhados sem cupom preservando o texto criativo completo (com finalização por Reply enviando o `meli.la/...`).
    - **Publicação direta do Telegram para o site:** `/subir_site` (publica `site/data` no GitHub na hora sem rechecar preços) e `/ciclo` (atualiza preços + regera site + `git_push=True`); `/ajuda` inclui exemplos prontos para copiar.
  - **Padrão visual aprovado para Telegram:** `card_telegram.png` (16:9, `1200×675`, foto real do produto à esquerda, comparativo com fonte grande à direita e barra de economia sem espaço morto) + legenda limpa em blocos + botões inline clicáveis (`inline_keyboard`).
  - **Site Comparador NO AR no GitHub Pages (`https://zebuscador.github.io/zebuscadorcasa/`):**
    - Subtítulo atualizado: *"Buscamos os melhores preços disponíveis."*
    - 3 seções dinâmicas: **Comparativos do dia**, **Lojas e campanhas em oferta** (com quebra de linha `white-space: pre-line` e cupom opcional) e **Cupons ativos do dia** (com botão de copiar).
    - Seção **Transparência e como funciona** com caixas sempre abertas e apenas 2 blocos: links de afiliado (sem iniciar com "Sim", destacando descontos exclusivos) e variação dinâmica de preços (removida a caixa que explicava o método de comparação).
    - Deploy automatizado em `.github/workflows/pages.yml` com jobs separados `build` + `deploy` (`needs: build`) e actions nativas Node.js 24 (`checkout@v7`, `configure-pages@v6`, `upload-pages-artifact@v5`, `deploy-pages@v5`), validado com sucesso no GitHub Actions.
  - **Automação completa:** `link_extractor`, `scoring` (Score 0–100: Spread 45, Cobertura 20, Histórico 25 com 2+ dias reais, Atratividade 10), `browser_researcher`, `coupon_parser`, `price_updater`, `telegram_bot`, `shopee_api` (**conectada e ativa**), `pipeline` (`run-cycle` + `publish_site_to_github`) e scripts Windows (`scripts/`).
- **Decisões técnicas e operacionais registradas:**
  - Mercado Livre (`meli.la`) expõe nome, preço ao vivo e imagem via OpenGraph sem navegador (URL social mantida como `jfelix` por limitação do ML no mesmo CPF).
  - **Regra crítica para links de canais oficiais (`bit.ly`):** links `bit.ly` dos canais do Telegram (mesmo quando a URL final contém `is_affiliate=true`) são genéricos e **não possuem sua tag pessoal de afiliado**. Sempre abrir logado e gerar o `meli.la/...` no ML ou deixar a Shopee API converter; o bot e `build_site.py` reforçam essa trava automaticamente.
  - **Estratégia "Isca + Vitrine" para promoções de loja inteira:** filtrar rigorosamente pelo nicho Casa, Cozinha & Eletroportáteis (ignorar lojas fora do nicho como cosméticos/skincare) e combinar 1 publicação/card da loja (`/loja` ou anúncio encaminhado) com 2–3 produtos campeões da marca comparados com a Shopee.
  - Shopee e Magalu não expõem preço em HTTP simples; não automatizar login/geração de link logado no ML/Magalu nem tentar contornar bloqueios anti-bot ou CAPTCHAs.
  - No Windows, ligar o bot via `scripts\iniciar_bot.bat` (ou `.venv\Scripts\python.exe -m src.cli bot`) e lembrar de fechar e reabrir a janela após atualizar o código do bot.
  - Regra de verdade histórica: média histórica e selo *"Menor histórico"* só são exibidos após **2 ou mais dias distintos** de coleta no SQLite.
  - **Estratégia de curadoria (Pipeline em 2 motores):** **Motor 1** com carteira fixa de 15–30 campeões de busca (histórico real, tráfego perene e aprovação na Amazon); **Motor 2** com giro geral de cupons usando link de campanha + 1 a 3 destaques cirúrgicos onde o cupom e seu teto de desconto geram economia real.

### Próximos passos (organizado para continuar em novo chat)
1. Adicionar `https://zebuscador.github.io/zebuscadorcasa/` na bio do Instagram `@zebuscadorcasa` (junto com `https://t.me/zebuscadorcasa`).
2. Cadastrar ~10 comparativos reais (ML + Shopee/Magalu) pelo `@zebuscadorcasabot`, publicar no canal e sincronizar o site com `/subir_site` (ou `.venv\Scripts\python.exe -m src.cli run-cycle --push`) para solicitar aprovação na **Amazon Associados** (Etapa 2).
3. **Concluído:** cálculo automático de preço estimado com cupom aplicado, vínculo produto ↔ cupom, expiração automática e exibição das imagens dos produtos nos cards do site.
4. **Backlog futuro (após consolidar o catálogo):** garimpar promoções, campanhas de categoria (`shopeeOfferV2`) e lojas com comissão turbinada (`shopOfferV2`) direto pela Shopee Affiliate Open API — já que a Shopee não oferece cupons exclusivos para afiliados, buscar diretamente via API substitui a dependência dos canais manuais.
5. **Backlog de conformidade ([docs/IDENTIFICACAO_CONTEUDO_PUBLICITARIO.md](docs/IDENTIFICACAO_CONTEUDO_PUBLICITARIO.md)):** revisar legendas e textos automáticos para posicionar a identificação publicitária (`#publi` / link de afiliado) logo no início das publicações (CONAR / CDC Art. 36).
6. *(Opcional)* Ativar agendamento diário no Windows (`scripts/instalar_agendamento.ps1`).
7. *(Opcional)* Ajustar layout/exibição da seção **"Lojas e campanhas em oferta"** no site conforme resultados dos primeiros testes reais.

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
