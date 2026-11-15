# Diagnóstico do provider de IA

## CoArena

A documentação oficial em `https://coarena.ai/docs` identifica a oferta como uma API de modelos gratuita e diz que as chaves permitem chamar modelos CoArena a partir de código próprio. A página extraída é curta e não documenta na página HTML lida o contrato completo dos endpoints, códigos de erro ou limites de cada modelo. O diagnóstico operacional deve, portanto, usar respostas reais de `/models` e `/chat/completions`; não se deve inferir que um HTTP 503 seja um erro de configuração local.

Referência consultada: [CoArena Model API](https://coarena.ai/docs).

## Configuração da aplicação Mercado

O adapter `openai-compatible` usa o modelo `deepseek-v4-1-flash-1017`, a base `https://coarena.ai/api/v1` e envia pedidos para `/chat/completions`. A chave `AI_API_KEY` deve ser configurada apenas no ambiente privado do backend; nunca a registe nem a inclua em respostas de erro.

Uma resposta HTTP 503 do serviço externo é propagada como HTTP 503 pela API, com uma indicação clara de indisponibilidade externa. Quando o corpo JSON inclui uma mensagem de erro, o backend expõe apenas uma versão curta, remove a chave e valores enviados no pedido, e não inclui headers nem corpo bruto. Não há fallback silencioso para regras ou respostas fictícias quando um provider LLM está seleccionado.


## Prova de conectividade em 13-11-2026

Com a chave disponibilizada pelo gestor (sem a gravar no projecto nem a imprimir), `GET https://coarena.ai/api/v1/models` devolveu HTTP 200 e incluiu `deepseek-v4-1-flash-1017` na lista. Uma chamada mínima, sem ferramentas, a `POST https://coarena.ai/api/v1/chat/completions` também devolveu HTTP 200 e respondeu `Mercado API test OK.`. Isto confirma que a base URL, o identificador do modelo e a autenticação conseguem funcionar para uma geração simples neste momento; não confirma ainda o ciclo de tool-calling usado pelo chat/recomendações nem a configuração em execução na máquina local.


## Teste com ferramentas

A primeira chamada ao provider usando as ferramentas reais do Mercado e `max_tokens=1200` devolveu HTTP 200 e um pedido de chamada a `get_sales_summary`. A primeira simulação manual do segundo round devolveu HTTP 400 porque o harness enviou os argumentos serializados como texto, em vez de seguir a normalização do serviço `assistant.py`. Repetindo o round com o formato que a aplicação usa, o provider respondeu HTTP 200 e pediu ferramentas adicionais; o HTTP 400 não era uma falha do código do Mercado.


### Interpretação do ciclo

O HTTP 400 do primeiro harness de segundo round foi provocado pelo próprio teste manual, que reencaminhou os argumentos em formato diferente do usado pelo serviço `assistant.py` (este converte as strings JSON recebidas da IA em objectos antes de montar o histórico). Repetindo o segundo round com a normalização efectivamente usada pela aplicação, o provider devolveu HTTP 200. O ciclo testado não reproduziu o 503. Assim, a hipótese de que o modelo/base/chave estejam permanentemente inválidos não é suportada pelos testes actuais; o 503 observado pode ter sido transitório ou a instância local pode estar a executar outra configuração. A resposta segura do backend deve ainda expor um diagnóstico curto, para que futuras falhas distingam indisponibilidade externa de configuração local.


## Comparação com o backend original

A comparação com `backend.zip` dentro do pacote enviado mostrou que `openai_compatible.py`, `factory.py`, `assistant.py` e `ai_recommendations.py` mantêm a mesma implementação do ZIP original. O cliente continua a chamar `{AI_BASE_URL}/chat/completions`, envia `AI_MODEL` e usa `max_tokens=1200` por padrão; o chat usa schemas de ferramentas e as recomendações enviam JSON sem tools. Os testes HTTP efectuados com a configuração/modelo indicados passaram pelo endpoint de texto e pela chamada de ferramenta. Portanto, o 503 reportado não aponta para uma regressão no caminho de requisição comparado; no teste actual, a indisponibilidade não se reproduziu.

## Teste de integração FastAPI — 13/11/2026

Com as variáveis CoArena indicadas pelo gestor, o FastAPI foi iniciado por `TestClient` contra um SQLite temporário vazio, sem seeds, sem registros de clientes e sem acesso à base local do gestor. O login temporário respondeu HTTP 200; `GET /api/v1/analytics/recommendations` e `POST /api/v1/assistant/ask` responderam ambos HTTP 200. O ficheiro SQLite temporário foi removido ao terminar. Esta prova não reprocessa o pedido que falhou no computador do gestor, mas confirma que os dois caminhos actuais do backend conseguem completar chamadas ao provider.


## Revalidação directa — 14/11/2026

A pedido do gestor, repeti os testes com a credencial fornecida sem a guardar nem imprimir: `GET /models` devolveu HTTP 200 e listou `deepseek-v4-1-flash-1017`; `POST /chat/completions`, usando esse modelo e um pedido de texto mínimo, devolveu HTTP 200 com conteúdo não vazio. Portanto, a base URL, a chave e o modelo responderam correctamente durante esta verificação directa. Isso não permite concluir por que uma execução específica no computador local recebeu HTTP 503; o caso continua compatível com indisponibilidade transitória ou processo local a carregar outro `.env`/valor. Reinicie o FastAPI e confirme que o processo lê o `.env` da pasta `backend`, sem acrescentar `/chat/completions` a `AI_BASE_URL`.


## Smoke test integrado com capacidade variável — 14/11/2026

Após a verificação directa que respondeu HTTP 200, executei novamente o FastAPI com a mesma configuração autorizada e um SQLite temporário vazio. O login respondeu HTTP 200; `GET /api/v1/analytics/recommendations` respondeu HTTP 200 neste cenário sem produtos/dados comerciais; `POST /api/v1/assistant/ask` devolveu HTTP 503 e o detalhe sanitizado do próprio provider foi: “The model provider is at capacity for Coarena right now. Try again shortly.” Isto confirma que o erro 503 visto no chat é uma indisponibilidade por capacidade do provider, não uma falha de autenticação nem um endpoint/base URL inválido. Como a primeira chamada simples tinha acabado de passar, a capacidade está variável. A resposta ao endpoint de recomendações com base vazia não é prova de geração IA nesse ramo; a rota pode devolver um conjunto vazio sem chamar o modelo. A chave não foi registada.


**Correcção da interpretação do smoke test:** `generate_ai_recommendations()` constrói o provider e chama `provider.complete()` mesmo quando o SQLite está vazio. Assim, o HTTP 200 de `/analytics/recommendations` confirma que essa geração IA passou; a chamada subsequente do chat falhou com a mensagem explícita de capacidade. Não foi um fallback de recomendações sem IA.
