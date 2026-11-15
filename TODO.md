# Mercado API — integração concluída

- [x] Ações estratégicas geradas pelo provider LLM activo, com contexto reunido por consultas de leitura pré-definidas.
- [x] Contexto agregado de vendas, clientes registados/avulsos, histórico mensal/sazonalidade, comportamento agregado, previsão, riscos e reposição.
- [x] Fontes de evidência validadas; sem nomes, emails, telefones ou cartões de clientes no prompt das recomendações.
- [x] Forecast e quantidades calculados pelo backend; LLM sem ferramentas na rota de recomendações, sem SQL livre e sem escrita no banco.
- [x] Rota protegida por administrador; provider ausente/falha resulta em erro explícito sem fallback que se faça passar por IA.
- [x] OpenAPI e documentação actualizados; suíte Python passou sem chamadas externas reais.
