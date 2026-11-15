# Integração LLM — arquitectura e contratos consultados

A integração usa uma interface interna comum `AssistantProvider`. O router FastAPI e o executor das ferramentas não conhecem o formato wire do fornecedor. Os adapters convertem o ciclo de ferramentas para OpenAI Responses, Chat Completions compatível (DeepSeek e endpoints OpenAI-compatible) ou Anthropic Messages.

## Protocolos externos

O adapter OpenAI usa `POST /v1/responses`, declara funções como ferramentas e continua a conversa com os blocos de saída e `function_call_output`, mantidos em memória apenas durante a requisição; envia `store=false` para evitar armazenar a resposta no provider. A documentação oficial descreve que a aplicação executa a função e envia o resultado de volta ao modelo; a API não executa a função do backend [1].

O adapter DeepSeek usa o formato Chat Completions compatível com a API OpenAI: `tools`, retorno `tool_calls`, resposta `role=tool` com `tool_call_id` e uma chamada de conclusão subsequente. A documentação DeepSeek ressalta que a função é implementada e executada pela aplicação cliente [2].

O adapter Anthropic usa `POST /v1/messages`, declara `input_schema`, interpreta blocos `tool_use`, executa as consultas localmente e responde com blocos `tool_result`. O código controla a execução do tool [3].

## Fronteira de segurança

O LLM só recebe sete ferramentas de leitura nomeadas e documentadas em `app/ai/tools.py`. Os argumentos são validados por modelos Pydantic com `extra=forbid`. Cada ferramenta usa consultas SQLAlchemy codificadas no backend; o modelo não recebe uma ferramenta SQL, conexão, ORM ou instrução para executar comandos. Escritas, checkout, stock adjustment e encomendas não estão disponíveis para o assistente.

Os resultados são limitados e agregados. A ferramenta de cliente não devolve nome, email, telefone ou número de cartão; devolve somente métricas de gasto/compras, categoria e produtos frequentes associados ao ID pedido. O router permanece protegido por `AdminUser`. O provider usa timeout, limites de rondas e contagem de chamadas; as mensagens e chaves não são registadas nos logs pela camada de provider.

A previsão, cobertura e quantidade sugerida de reposição continuam calculadas no backend pelo serviço determinístico existente. O LLM interpreta e explica esses resultados, não calcula a quantidade como fonte de verdade. Sem histórico mensal real, nenhuma baseline é inventada. O modo `AI_PROVIDER=rules` continua disponível sem enviar dados a fornecedores externos.

## Referências

[1]: https://developers.openai.com/api/docs/guides/function-calling "OpenAI function calling"
[2]: https://api-docs.deepseek.com/guides/tool_calls "DeepSeek tool calls"
[3]: https://platform.claude.com/docs/en/build-with-claude/tool-use "Anthropic tool use with Claude"
