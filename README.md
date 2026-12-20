# SmartBuy API — FastAPI com tool calling

Backend REST Python/FastAPI alinhado aos contratos camelCase do frontend Angular SmartBuy. Inclui SQLAlchemy, SQLite para execução local, PostgreSQL via Docker Compose, autenticação Bearer, previsão determinística de stock/vendas, Swagger/OpenAPI e assistente opcional com function calling.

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

Com Docker Compose, o serviço `db` inicia PostgreSQL 16 e a API liga-se a ele. O Compose inicia sem seeds. As variáveis `SMTP_*` e `MARKETING_*` são encaminhadas ao container; configure-as no `.env` local e active o worker só quando o SMTP estiver pronto.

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
  "allowWebSearch": false,
  "history": [
    {"role": "user", "content": "Resume as compras da última semana."},
    {"role": "assistant", "content": "Foram 12 compras concluídas."}
  ]
}
```

`history` é opcional e aceita no máximo 12 mensagens anteriores `user`/`assistant`, com até 2.000 caracteres cada. A API usa-as apenas como contexto para aquela chamada; não as persiste no servidor. O Angular guarda as conversas no armazenamento local do navegador e envia o contexto recente quando o utilizador continua a conversa. `allowWebSearch` é consentimento pontual, falso por omissão. `GET /api/v1/assistant/capabilities` informa se a pesquisa pública está configurada.

Para activar pesquisa pública, configure `ASSISTANT_WEB_SEARCH_ENABLED=true` e `TAVILY_API_KEY` no backend; `TAVILY_BASE_URL` pode manter o endpoint oficial. A pesquisa só ocorre quando o utilizador também envia `allowWebSearch=true`, a pergunta corresponde a um tópico geral permitido e não contém termos locais/pessoais detectados. A aplicação envia apenas uma consulta canónica fixa, nunca a pergunta original, histórico ou dados da loja; os excertos externos aparecem como fonte web separada e não podem substituir preços, stock, compras, clientes ou outras respostas internas. Por omissão, a pesquisa fica desligada e não há chamadas externas.

Resposta compatível com o frontend:

```json
{
  "answer": "...",
  "mode": "openai",
  "generatedAt": "2026-11-12T22:00:00+01:00",
  "sources": [{"kind":"database","label":"Produtos vendidos no período consultado"}],
  "webSearchUsed": false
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
| Mensagens Inteligentes | `GET /marketing/customers/eligible`, `GET /marketing/customers/{customerId}/habits`, `POST /marketing/messages/generate`, `GET/PATCH /marketing/messages`, `POST /marketing/messages/{id}/approve`, `POST /marketing/messages/{id}/regenerate`, `POST /marketing/queue`, `GET /marketing/batches[/{batchId}]` |

## Testes

```bash
pip install -r requirements.txt
pytest -q
```

Os testes usam uma base SQLite temporária e chamam seeds explicitamente para verificar contratos, autenticação, vendas, stock e analytics. Nenhum dado de teste é semeado no banco normal por omissão.

## Documentação de arquitectura e fontes

A descrição dos formatos de tool calling e as referências oficiais consultadas estão em [docs/ai-integration.md](docs/ai-integration.md). A implementação correspondente está em `app/ai/providers/` e `app/ai/tools.py`.

## Fotografias, consentimento e Mensagens Inteligentes
O gestor pode enviar `imageUrl` HTTP ou HTTPS no cadastro ou edição de um produto. O backend valida o esquema, host e limite de 500 caracteres, guarda a URL no campo `image_url` e não faz pedidos de rede para a imagem. Campos nutricionais são facultativos; só os marcados como verificados, com fonte e porção, são apresentados como nutrição confirmada.

`marketingOptIn` é falso por omissão. A lista de destinatários inclui apenas clientes com consentimento activo e email não vazio. O perfil de hábitos é uma consulta read-only que faz JOIN de `Customer`, compras concluídas, linhas de compra e produtos; apresenta frequência, produtos, datas/horas, sazonalidade observada e intervalo médio. A próxima recompra só é estimada quando existem pelo menos três datas distintas (dois intervalos positivos). A ferramenta `get_customer_purchase_habits` é registada numa allowlist, com argumentos tipados e escopo por token opaco; não aceita SQL livre. A IA não recebe nome/email/telefone/cartão do destinatário. Produtos recomendados são filtrados pelo backend contra compras reais, produtos activos e stock positivo; IDs retornados pelo provider são cruzados com os candidatos. Valores nutricionais só são divulgados se verificados. O provider redige texto, nunca envia email; conteúdo inválido, não fundamentado ou com alegações não verificáveis é rejeitado e não cria um rascunho alternativo. Cada mensagem guarda um snapshot JSON versionado no campo existente (sem alteração de schema/migração), com preço, quantidade habitual observada, stock, disponibilidade, subtotal e total; listas JSON antigas continuam legíveis. A aprovação, a entrada na fila e o worker revalidam preço e stock.

Todas as rotas seguintes requerem Bearer de administrador:
| Método e rota | Uso |
|---|---|
| `GET /api/v1/marketing/customers/eligible` | Clientes com opt-in e email; retorna apenas `{id,name,email}`. |
| `GET /api/v1/marketing/customers/{customerId}/habits` | Perfil histórico observado, sem contactos nem cartão. |
| `POST /api/v1/marketing/messages/generate` | `{audience:"allEligible"|"selected",customerIds?:string[]}`; produz batch de rascunhos, com contagens geradas/ignoradas. |
| `GET /api/v1/marketing/messages?status=draft|approved|queued|sending|sent|failed` | Lista mensagens e conteúdo/produtos/recomendação. |
| `PATCH /api/v1/marketing/messages/{id}` | Edita assunto e corpo antes do envio; se estava aprovada, volta a rascunho e exige nova aprovação. |
| `POST /api/v1/marketing/messages/{id}/approve` | Revalida consentimento e email antes da aprovação explícita. |
| `POST /api/v1/marketing/messages/{id}/regenerate` | Regenera um rascunho elegível; mensagens enfileiradas/enviadas não podem ser alteradas. |
| `POST /api/v1/marketing/queue` | Enfileira uma ou várias mensagens aprovadas; `intervalSeconds` opcional (1–3600); retorna `deliveryBatchId`, `queuedCount` e `intervalSeconds`. |
| `GET /api/v1/marketing/batches` | Progresso dos batches de entrega: total, enviadas, falhadas, na fila e percentagem. |
| `GET /api/v1/marketing/batches/{batchId}` | Progresso de um batch, incluindo intervalo. |

Os dados persistem em tabelas aditivas `marketing_generation_batches`, `marketing_messages`, `marketing_delivery_batches` e `marketing_queue`; uma restrição `UNIQUE` impede que a mesma mensagem seja enfileirada mais de uma vez. A fila é sequencial e durável, sem calendário, data futura nem envio antes de enqueue. Uma lease persistente no banco serializa workers de vários processos/instâncias, renova-se durante operações SMTP lentas e impõe o cooldown global entre envios. O worker só inicia com `MARKETING_WORKER_ENABLED=true` e configuração SMTP completa. O padrão é desligado; `MARKETING_DEFAULT_INTERVAL_SECONDS=60`, `MARKETING_WORKER_POLL_SECONDS=2` e `MARKETING_MAX_ATTEMPTS=3` definem predefinições. O intervalo do batch é limitado a 1–3600 segundos.

Antes de cada SMTP, o worker revalida consentimento/email e disponibilidade dos produtos recomendados. Falhas comprovadamente seguras podem repetir automaticamente até ao máximo configurado; uma desconexão durante a transferência ou resultado SMTP ambíguo é marcado falhado e nunca repetido automaticamente. `SMTP_FROM` é opcional (fallback para `SMTP_USER`); configure STARTTLS e uma credencial de aplicação apenas em ambiente privado. Os testes usam provider/SMTP falsos, SQLite temporário e não contactam serviços externos. A tabela/modelo `notifications` legados e os dados existentes são preservados; não há migração destrutiva.

## Categorias fixas de produtos

A migração aditiva cria `product_categories`; em cada arranque, `seed_product_categories()` insere/actualiza apenas a lista-mestre de 28 categorias, mesmo quando `SEED_ON_STARTUP=false`. Esse seed não cria clientes, produtos, compras nem vendas. O formulário Angular obtém as opções pela rota autenticada `GET /api/v1/products/categories` (`string[]`) e envia a categoria seleccionada no cadastro. A API rejeita nomes fora da lista e mantém intactas categorias históricas já gravadas em produtos legados.

Este repositório não deve conter credenciais, URLs de bases de dados com passwords nem dumps. Configure segredos localmente por variáveis de ambiente e rode-os se tiverem sido partilhados ou publicados.
