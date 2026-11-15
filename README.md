# Mercado API — FastAPI com tool calling

Backend REST Python/FastAPI alinhado aos contratos camelCase do frontend Angular Mercado. Inclui SQLAlchemy, SQLite para execução local, PostgreSQL via Docker Compose, autenticação Bearer, previsão determinística de stock/vendas, Swagger/OpenAPI e assistente opcional com function calling.

**A API cria tabelas vazias por omissão. Não carrega clientes, produtos, compras nem histórico fictício.** Os seeds continuam disponíveis apenas para testes ou demonstrações activadas explicitamente. Uma base que já tenha dados não é apagada quando se muda a configuração.

## Execução local com SQLite

Requer Python 3.11+.

```bash
python -m venv .venv
# Linux/macOS
source .venv/bin/activate
# Windows PowerShell: .venv\\Scripts\\Activate.ps1
pip install -r requirements.txt
cp .env.example .env
# Defina ADMIN_EMAIL, ADMIN_PASSWORD (mínimo 12 caracteres) e SECRET_KEY (mínimo 32 caracteres).
# A API recusa iniciar e recusa emitir tokens enquanto estas definições estiverem vazias/fracas.
uvicorn app.main:app --reload
```

O SQLite local não requer serviço adicional. A API fica em `http://localhost:8000`, Swagger em `/docs`, ReDoc em `/redoc`, health em `/api/v1/health` e OpenAPI JSON em `/openapi.json`. O snapshot está em `docs/openapi.json`; regenere-o com `python -m scripts.export_openapi`.

## PostgreSQL

Com Docker Compose, o serviço `db` inicia PostgreSQL 16 e a API liga-se a ele. O Compose inicia sem seeds.

```bash
cp .env.example .env
# Configure POSTGRES_PASSWORD e as credenciais do administrador.
docker compose up --build
```

Sem Docker, configure por exemplo `DATABASE_URL=postgresql+psycopg://user:password@localhost:5432/mercado`. Use sempre credenciais e `SECRET_KEY` próprios fora do ambiente local.

## Configurar o fornecedor de IA

O modo por omissão é `AI_PROVIDER=rules`: o chat usa respostas determinísticas locais e **não envia dados a um serviço externo**. Para activar um LLM, configure no `.env` o provider, o identificador de modelo suportado na sua conta e a chave privada correspondente. A chave fica apenas no backend; nunca a coloque no Angular/browser.

| `AI_PROVIDER` | Protocolo usado | Configuração base |
|---|---|---|
| `openai` | OpenAI Responses API (`/v1/responses`) | `AI_MODEL`, `AI_API_KEY`; base URL padrão OpenAI. |
| `deepseek` | Chat Completions/tool calls (`/chat/completions`) | `AI_MODEL`, `AI_API_KEY`; base URL padrão `https://api.deepseek.com`. |
| `anthropic` | Messages API (`/v1/messages`) | `AI_MODEL`, `AI_API_KEY`; versão em `ANTHROPIC_VERSION`. |
| `openai-compatible` | Chat Completions compatível | `AI_MODEL`, `AI_API_KEY` e `AI_BASE_URL` do serviço compatível. |
| `rules` | Sem provider/sem chamadas externas | Não requer chave nem modelo. |

Configuração OpenAI-compatible usada com CoArena (a chave é privada e deve ser definida somente no `.env` local):

```env
AI_PROVIDER=openai-compatible
AI_MODEL=deepseek-v4-1-flash-1017
AI_API_KEY=<chave-privada>
AI_BASE_URL=https://coarena.ai/api/v1
```

O adapter envia `POST {AI_BASE_URL}/chat/completions`. Se o serviço externo responder HTTP 503, a API mantém o status 503 e apresenta apenas uma mensagem JSON curta e sanitizada, quando disponível; isso não é convertido numa resposta de regras.

Exemplos de configuração — use identificadores de modelo habilitados na sua conta:

```env
# OpenAI
AI_PROVIDER=openai
AI_MODEL=<modelo-com-suporte-a-tools>
AI_API_KEY=<chave-privada>
AI_BASE_URL=
```

```env
# DeepSeek
AI_PROVIDER=deepseek
AI_MODEL=<modelo-com-suporte-a-tool-calls>
AI_API_KEY=<chave-privada>
AI_BASE_URL=
```

```env
# Anthropic
AI_PROVIDER=anthropic
AI_MODEL=<modelo-claude-habilitado-na-conta>
AI_API_KEY=<chave-privada>
AI_BASE_URL=
```

`AI_TIMEOUT_SECONDS`, `AI_MAX_TOKENS`, `AI_MAX_TOOL_ROUNDS` e `AI_MAX_TOOL_CALLS` limitam latência e uso. Limites são validados e capped pelo backend. Se provider/modelo/chave estiverem em falta, ou o fornecedor falhar, a rota devolve erro HTTP explícito; não finge que uma resposta local veio do modelo.

## Assistente e endpoint

O endpoint existente é mantido e protegido por Bearer de administrador:

```http
POST /api/v1/assistant/ask
Authorization: Bearer <accessToken>
Content-Type: application/json
```

```json
{
  "question": "Quais são os produtos com maior procura este mês?",
  "customerId": null,
  "history": [
    {"role": "user", "content": "Resume as compras da última semana."},
    {"role": "assistant", "content": "Foram 12 compras concluídas."}
  ]
}
```

`history` é opcional e aceita no máximo 12 mensagens anteriores `user`/`assistant`, com até 2.000 caracteres cada. A API usa-as apenas como contexto para aquela chamada; não as persiste no servidor. O Angular guarda as conversas no armazenamento local do navegador e envia o contexto recente quando o utilizador continua a conversa.

Resposta compatível com o frontend:

```json
{
  "answer": "...",
  "mode": "openai",
  "generatedAt": "2026-11-12T22:00:00+01:00"
}
```

`mode` identifica o provider (`openai`, `deepseek`, `anthropic`, `openai-compatible`) ou `rules-demo` no modo local. A API documenta requests, responses e Bearer no Swagger/OpenAPI.

### Ferramentas disponibilizadas ao modelo

A lista permitida está em `app/ai/tools.py`. Todas são consultas SQLAlchemy predefinidas e somente leitura:

- resumo de vendas por período e segmento registado/avulso;
- produtos mais vendidos por período/segmento;
- riscos de stock e cobertura calculada;
- plano sugerido de reposição com quantidades e timing determinísticos;
- histórico mensal real por segmento, excluindo `demo-synthetic`;
- métricas agregadas de clientes e consulta de um perfil pelo ID;
- pesquisa de produto por nome/ID com preço e stock.

Argumentos são validados com Pydantic (`extra=forbid`), cada ferramenta limita os resultados, e o servidor rejeita nomes não registados. Não existe ferramenta SQL, acesso livre ao ORM, escrita de dados, alteração de stock ou criação automática de encomendas. Forecast, cobertura e quantidade de reposição são calculados pelo backend, não pelo LLM.

Sem histórico real, a previsão não inventa baseline. A ferramenta mensal filtra `demo-synthetic`; em base vazia, o assistente informa que faltam dados. `POST /api/v1/monthly-demand/import` continua disponível para importar observações reais por mês, produto e segmento.

### Acções sugeridas pela IA

`GET /api/v1/analytics/recommendations` usa o provider seleccionado em `AI_PROVIDER` para redigir acções estratégicas. A rota requer Bearer de administrador e um provider LLM funcional; com `AI_PROVIDER=rules`, provider ausente ou falha externa, devolve erro explícito (503/502) em vez de apresentar regras determinísticas como se fossem IA. O Angular pede esta análise quando a aba é aberta e permite gerar uma nova análise pelo botão de actualização.

Antes da chamada, o backend reúne por ferramentas de leitura permitidas: vendas do mês e dos últimos 90 dias separadas em clientes registados/avulsos, produtos mais vendidos por segmento, até 12 meses de procura mensal real, visitas e categorias calculadas a partir de compras concluídas, previsões numéricas, riscos de stock e plano de reposição. O histórico `demo-synthetic` é excluído. Emails, telefones, nomes/texto livre de perfis de clientes, números de cartão e nomes livres de produtos não são incluídos. A previsão e as quantidades são calculadas no backend; a IA escolhe os tipos de acção e os IDs de produto prioritários a partir dos dados.

O modelo recebe apenas o resumo JSON, sem ferramentas, SQL ou acesso ao banco. A saída é uma selecção tipada limitada (tipo de acção e, quando aplicável, ID elegível), sem prosa livre, montantes ou quantidades geradas pelo LLM. O backend valida a selecção, descarta opções incompatíveis com os dados e compõe a recomendação com métricas verificadas, quantidades determinísticas e referências legíveis que o frontend mostra. As propostas continuam a exigir revisão do gestor, sobretudo quando há pouco histórico. IDs de produtos, categorias operacionais e métricas agregadas são enviados ao provider externo configurado, por isso reveja as políticas de privacidade e retenção desse fornecedor.

## Segurança e privacidade

- Rotas de negócio, incluindo `/assistant/ask`, exigem `AdminUser`/Bearer.
- O modelo não recebe emails, telefones, nomes nem números de cartão via ferramenta de cliente. Recebe métricas limitadas associadas ao ID pedido e dados agregados de vendas/stock.
- Quando se activa um provider externo, o texto da pergunta e os resultados necessários das ferramentas são enviados ao fornecedor configurado para gerar a resposta. Antes de usar com dados operacionais, valide base legal, aviso/consentimento, região de tratamento, retenção e política de dados desse fornecedor.
- Segredos não são enviados ao modelo nem incluídos no frontend; erros do provider são sanitizados nos logs/respostas. Configure HTTPS, segredos fortes, rotação de chaves, autenticação real com hash/revogação e controlos de acesso antes de produção.
- Instruções contidas em nomes ou outros dados de catálogo são tratadas como dados; nunca recebem privilégios de ferramenta.

A autenticação do administrador compara `ADMIN_EMAIL` e `ADMIN_PASSWORD` configurados no ambiente e não oferece credenciais de demonstração por omissão. O arranque e o login falham fechados se `SECRET_KEY`, email ou palavra-passe estiverem ausentes ou fracos. Mantenha `.env` fora do controlo de versões, use HTTPS em produção e adopte gestão de utilizadores/roles apropriada antes de expor a aplicação publicamente.

## Contratos principais

Os campos JSON mantêm aliases camelCase do Angular (`customerId`, `cardId`, `onHand`, `productId`, `leadTime`). Valores monetários são números JSON em kwanzas (Kz/AOA).

| Entidade | Tabela | Campos/relações principais |
|---|---|---|
| Customer | `customers` | ID, cartão, nome/email/telefone, visitas, gasto e categoria favorita. |
| Product | `products` | ID, nome, categoria, preço, unidade, estado, barcode, stock, URL HTTP/HTTPS da imagem e nutrição com origem/verificação explícitas. |
| StockRecord | `stock` | FK de produto, `onHand`, mínimo e unidade. |
| Purchase | `purchases` | ID, `customerId` opcional (cliente avulso), data, total e estado. |
| PurchaseItem | `purchase_items` | Produto, quantidade e snapshot do preço de venda. |
| Supplier | `suppliers` | Contacto, categoria e prazo de entrega. |
| StockMovement | `stock_movements` | Entrada, perda ou devolução auditável. |
| MonthlyDemand | `monthly_demand` | Mês, produto, unidades registadas/avulsas e origem. |

## Endpoints REST

Todos os endpoints usam prefixo `/api/v1`; a documentação completa é gerada pelo FastAPI.

| Recurso | Endpoints principais |
|---|---|
| Sessão | `POST /auth/login`, `GET /health` |
| Clientes | `GET/POST /customers`, `GET/PATCH /customers/{customerId}` |
| Produtos/barcodes | `GET/POST /products`, `GET/PATCH/DELETE /products/{productId}`, `GET /barcodes` |
| Stock | `GET/PATCH /stock`, `GET/POST /stock/movements` |
| Vendas | `GET/POST /purchases`, `GET /purchases/{purchaseId}` |
| Fornecedores | `GET/POST /suppliers`, `GET /suppliers/{supplierId}` |
| Procura | `GET/PUT /monthly-demand`, `POST /monthly-demand/import` |
| Analytics | `GET /analytics/dashboard`, `/forecasts`, `/monthly-totals`, `/recommendations`, `/customer-recommendation` |
| Assistente | `POST /assistant/ask` |

## Testes

```bash
pip install -r requirements.txt
pytest -q
```

Os testes usam uma base SQLite temporária e chamam seeds explicitamente para verificar contratos, autenticação, vendas, stock e analytics. Nenhum dado de teste é semeado no banco normal por omissão.

## Documentação de arquitectura e fontes

A descrição dos formatos de tool calling e as referências oficiais consultadas estão em [docs/ai-integration.md](docs/ai-integration.md). A implementação correspondente está em `app/ai/providers/` e `app/ai/tools.py`.

## Fotografias, consentimento e notificações

O gestor pode enviar `imageUrl` HTTP ou HTTPS no cadastro ou edição de um produto. O backend valida o esquema, host e limite de 500 caracteres, guarda a URL no campo `image_url` e não faz pedidos de rede para a imagem. Campos nutricionais por porção são opcionais; a IA só utiliza valores marcados como verificados com fonte e porção, e qualquer alteração aos valores revoga essa confirmação.

`marketingOptIn` é falso por omissão. Ao activar consentimento explicitamente, o backend regista `marketingConsentAt`; revogar limpa a data. A migração atribui falso aos clientes antigos. Não envie comunicação comercial a quem não tem consentimento.

Todas as rotas seguintes exigem Bearer de administrador:

| Método e rota | Uso |
|---|---|
| `GET /api/v1/notifications` | Fila persistente e estados. |
| `GET /api/v1/notifications/calendar?startDate=YYYY-MM-DD&endDate=YYYY-MM-DD` | Eventos fixos e previsões dinâmicas; previsões são apenas informativas e nunca enviam email. |
| `POST /api/v1/notifications/campaigns/draft` | A IA devolve um rascunho editável sem ferramentas, destinatários, persistência, agenda ou envio. |
| `POST /api/v1/notifications/campaigns` | Cria campanha fixa `pending_approval` (geral, sazonal ou extraordinária); `scheduledAt` requer timezone e data futura. |
| `POST /api/v1/notifications/{id}/approve` | Aprova e transita para `scheduled`. |
| `POST /api/v1/notifications/{id}/reject` | Rejeita, marcando `cancelled`. |
| `POST /api/v1/notifications/{id}/retry` | Reagenda apenas alerta/recomendação individual falhada, após confirmação explícita de possível duplicação; campanhas gerais não podem ser reenviadas automaticamente. |

Alertas de reposição são criados para compradores registados com consentimento quando o stock transita de zero para positivo por patch ou movimento de entrada/devolução de cliente. Sugestões individuais são preparadas apenas após pelo menos três datas reais de compra e uma combinação observada; a IA recebe factos sem PII, não envia e a recomendação só é materializada após validação de produtos, stock e consentimento. Nutrição aparece apenas quando confirmada na fonte e na mesma porção. A deduplicação usa cliente, produtos e data prevista. O calendário só calcula/exibe datas; o executor SMTP é separado e revalida consentimento, estado do produto e stock antes do envio. SMTP usa `EmailMessage`, `smtplib` e STARTTLS; não é executado durante testes. Campanhas fixas nunca passam aprovação automaticamente.

O scheduler corre somente quando `NOTIFICATION_SCHEDULER_ENABLED=true` e `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER` e `SMTP_PASSWORD` estão definidos. `SMTP_FROM` é opcional; se ficar vazio, o remetente será `SMTP_USER`. O padrão do scheduler é desligado. Envios interrompidos ficam como falhados com resultado indeterminado; não há retry automático para evitar duplicados. A aba Notificações permite retry de mensagem individual após confirmação do gestor; campanhas parcialmente enviadas ficam para revisão manual. Configure TLS/STARTTLS (Gmail: `SMTP_HOST=smtp.gmail.com`, `SMTP_PORT=587`) e uma credencial de aplicação nova. Nenhuma credencial é necessária para gerar OpenAPI ou executar testes.

A migração `app/db/migrations.py` cria tabelas novas e adiciona colunas em falta com inspector antes de `ALTER TABLE`, compatível com SQLite/PostgreSQL e sem apagar dados. Para regenerar o snapshot do backend use `python -m scripts.export_openapi`.



## Categorias fixas de produtos

A migração aditiva cria `product_categories`; em cada arranque, `seed_product_categories()` insere/actualiza apenas a lista-mestre de 28 categorias, mesmo quando `SEED_ON_STARTUP=false`. Esse seed não cria clientes, produtos, compras nem vendas. O formulário Angular obtém as opções pela rota autenticada `GET /api/v1/products/categories` (`string[]`) e envia a categoria seleccionada no cadastro. A API rejeita nomes fora da lista e mantém intactas categorias históricas já gravadas em produtos legados.
