# LEAP AI Assistant — passagem de contexto para um agente

A Lia é a assistente virtual de pré-vendas da Leapmotor. O fluxo principal ajuda o cliente a conhecer C10 e B10, ver fotos aprovadas, esclarecer dúvidas técnicas, escolher conforme a rotina e registrar interesse em visitar a loja. O MVP pode ser demonstrado pelo chat web local com SQLite, sem conta de LLM, WhatsApp ou CRM.

**Escopo para o agente que recebe este briefing:** leia o documento e os arquivos de referência para entender o projeto. Use os comandos do MVP apenas como referência. Não execute o CLI ou o servidor, altere configurações, habilite canais ou faça deploy sem um pedido explícito.

## Ponto de partida

- Referência em 30/11/2026: branch `deploy/lia-visit-8a02d99`, commit `8a02d99`. Confira `git status --short` e `git log -5 --oneline` ao assumir. A branch de um checkout não comprova a versão em execução no piloto.
- Neste checkout há trabalho local em `app/agent/service.py`, `app/agent/discovery.py` e `tests/unit/test_broad_vehicle_interest.py`. O trabalho trata de interesse ainda genérico em veículos. Em outro checkout, confirme se esses arquivos acompanharam a entrega antes de assumir que o comportamento faz parte do commit.
- Leia [AGENTS.md](../AGENTS.md). Preserve alterações existentes, use fixtures sintéticas e registre comandos, resultados e limitações. Merge, push, deploy e chamadas reais ao WhatsApp ou Syonet exigem autorização. Mantenha credenciais e dados de atendimento fora de commits, logs e transcrições.

## Como o sistema funciona

```mermaid
flowchart LR
  web["Chat web / API local"] --> api["FastAPI"]
  cli["Terminal"] --> graph["SalesAgent / LangGraph"]
  wa["WhatsApp / Evolution API"] --> webhook["Webhook FastAPI"]
  webhook --> queue["Inbox e outbox SQLite"]
  queue --> worker["Worker do WhatsApp"]
  worker --> graph
  api --> graph
  graph --> catalog["Catálogo e mídia aprovados"]
  graph --> llm["LLM opcional"]
  graph --> memory["Memória e oportunidades locais"]
  graph --> policy["Validação comercial e de resposta"]
```

| Área | Onde começar |
| --- | --- |
| Inicialização e canais | [app/main.py](../app/main.py), [app/api/chat.py](../app/api/chat.py), [app/api/web_chat.py](../app/api/web_chat.py), [app/cli.py](../app/cli.py) |
| Fluxo da Lia | [app/agent/service.py](../app/agent/service.py), [app/agent/composition.py](../app/agent/composition.py), [workflow](lia-workflow.md) |
| Catálogo e fatos | [app/catalog](../app/catalog), [catálogo revisado](../data/validation/grounding), [app/agent/grounding.py](../app/agent/grounding.py), [mídia](../assets/MEDIA-NOTICE.md) |
| Regras e contrato de saída | [app/policy/commercial.py](../app/policy/commercial.py), [app/domain/response.py](../app/domain/response.py), [contratos](contracts.md) |
| Persistência, consentimento e encaminhamento | [app/pilot_store.py](../app/pilot_store.py), [app/handoff](../app/handoff), [runbook do piloto](pilot-runbook.md) |
| WhatsApp | [app/api/evolution.py](../app/api/evolution.py), [app/channels](../app/channels), [runbook Evolution](evolution-pilot.md) |
| Conhecimento técnico | [app/knowledge](../app/knowledge), [ADR](adr-lia-knowledge.md), [Checkpoint A.1](knowledge/checkpoint-a1.md) |

A Lia usa um grafo compartilhado entre canais. O ciclo da sessão precede a interpretação, a política comercial, a seleção de ferramentas, a composição e a validação de saída. Os especialistas internos, quando habilitados, são rotas do mesmo grafo. O backend vincula veículo, motorização, fonte e mídia a registros aprovados. O LLM pode ajudar na interpretação e redação. A autorização de ações e as regras comerciais são do backend.

## O que já foi feito

- **Pré-vendas consultivas.** Apresentação da Lia, nome opcional, seleção por modelo e motorização, fatos e fotos revisados, qualificação progressiva e registro de preferência de visita. O registro representa interesse do cliente. Agendamento e disponibilidade dependem da loja.
- **Canais.** Terminal, API local com autenticação e chat web privado. O piloto WhatsApp descrito no repositório usa Evolution para texto e imagens, com webhook, deduplicação, inbox/outbox e revisão de envios incertos.
- **Memória comercial.** SQLite guarda contexto por contato, oportunidades locais e estado do atendimento nos canais configurados. Há exclusão de dados e suporte a encaminhamento local mediante configuração. Atendimento humano depende de solicitação explícita e compartilhamento de dados depende de consentimento.
- **Política comercial.** A Lia se identifica como IA. **Regra de preço (desde 03/12/2026):** a Lia informa somente preços iniciais da tabela aprovada em [`data/validation/pricing/starting-prices.json`](../data/validation/pricing/starting-prices.json), sempre com "sujeito a confirmação na loja", e usa o preço como convite para a visita. A tabela é por versão: B10 elétrico R$ 182.990,00, B10 ultra-híbrido R$ 179.990,00, C10 elétrico R$ 214.990,00 e C10 ultra-híbrido R$ 219.990,00. Quando a versão foi citada ou escolhida, vale o preço dela. Sem versão, a Lia informa o "a partir de" do modelo, que é o menor preço entre as versões (B10 R$ 179.990,00; C10 R$ 214.990,00). Parcelas, taxas, descontos, promoções, valor de usado, promessas de estoque, reserva e conclusão de venda continuam fora do atendimento. Fatos técnicos exigem evidência aprovada. Diagnóstico e assistência técnica ficam fora do piloto comercial.
- **Funil de visita (opt-in, `LIA_VISIT_FUNNEL_ENABLED`).** [`app/agent/visit_funnel.py`](../app/agent/visit_funnel.py) é o único dono do convite, da coleta de dia e período e do fechamento. Ele roda depois do grafo, em `SalesAgent.apply_visit_funnel`. Lê dia e período em qualquer turno, valida contra `LIA_SHOWROOM_HOURS`, convida a cada sinal de interesse (no máximo mais um convite depois de uma recusa) e fecha com tipo, modelo, dia e período, loja e "A equipe da loja vai te chamar aqui no WhatsApp para confirmar.", **sem prometer prazo de resposta**. Não pergunta cidade. Pedido de test drive vira agendamento, não oferta de consultor. Veja a seção sobre o aviso ao vendedor em [contratos](contracts.md#funil-de-visita-e-aviso-ao-vendedor). Casos de aceite: `tests/unit/test_visit_funnel.py`.
- **Recursos opt-in.** O código tem especialistas internos, novo ciclo de sessão, composição contextual, entrada de voz com transcrição e Lia Knowledge. Confira as flags de cada ambiente antes de atribuir essas capacidades ao piloto ativo. Os manuais passam por extração e revisão com rastreabilidade de página. O RAG documental segue em avaliação e desativado no piloto comercial documentado.

## O que falta

1. **Aviso real ao vendedor.** O funil grava o pedido de visita na oportunidade local e chama um `VisitNotifier`. O adaptador `local` só registra um evento e não avisa nenhuma pessoa. Defina com a operação quem acompanha os pedidos (Syonet, alerta ou painel) e valide a entrega. Só depois disso faz sentido discutir um prazo de resposta no texto.
2. **Qualidade de atendimento e conteúdo.** Avaliar conversas sintéticas completas, medir continuidade, perguntas repetidas, fallbacks e grounding. Ampliar catálogo técnico e mídia com aprovação, proveniência e escopo de uso. Para Knowledge, validar aplicabilidade dos manuais por versão e ano-modelo e comparar a recuperação em perguntas com gabarito antes de ativar no atendimento.
3. **CRM e encaminhamento externo.** Definir com a operação o contrato Syonet, os campos mínimos, o consentimento e a rotina de revisão. Validar idempotência e resultado de entrega em sandbox autorizado. O fluxo local persiste a oportunidade e permite exercitar o preparo do encaminhamento.
4. **Operação e escala.** Alinhar a [arquitetura](architecture.md), o Compose e o readiness com o runtime do piloto. Hoje o caminho local usa um processo e SQLite. Antes de colocar réplicas, tratar o limite de 128 conversas em memória por agente, sessões web locais e recuperação da fila entre workers. Depois validar concorrência, recuperação, backup, retenção, métricas e consumo.
5. **Piloto ampliado.** Definir critérios de entrada e saída com o operador, validar qualidade do provedor com orçamento autorizado e documentar rollback e rotina de acompanhamento.

## Referência de execução do MVP local

Use Python 3.12+ a partir da raiz do repositório. Se já existir uma `.venv` funcional, reutilize-a.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev,knowledge-audit]'
```

### Terminal

```bash
LLM_PROVIDER=disabled LIA_KNOWLEDGE_ENABLED=false LIA_ORCHESTRATION_ENABLED=false \
  python -m app.cli --reviewed-catalog
```

Digite `Oi`, teste uma consulta sobre o B10 e saia com `/sair`. O terminal exibe IDs de mídia. Use o chat web para ver a galeria.

### Chat web com SQLite isolado

Abra o servidor em loopback. O comando usa uma senha digitada sem eco, um banco temporário e variáveis de ambiente com prioridade sobre o `.env`. Use uma senha de teste com ao menos 12 caracteres.

```bash
leap_demo_dir=$(mktemp -d)
read -rsp 'Senha local de teste: ' leap_demo_password
printf '\n'

env APP_ENV=local \
  WEB_CHAT_PASSWORD="$leap_demo_password" \
  PILOT_DB_PATH="$leap_demo_dir/demo.sqlite3" \
  LLM_PROVIDER=disabled \
  EVOLUTION_ENABLED=false EVOLUTION_SEND_ENABLED=false EVOLUTION_AUDIO_ENABLED=false \
  LIA_KNOWLEDGE_ENABLED=false LIA_ORCHESTRATION_ENABLED=false \
  LIA_SALES_FOCUS_ENABLED=true LIA_CONVERSATION_V2_ENABLED=true LIA_HANDOFF_MODE=disabled \
  python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

unset leap_demo_password
```

Abra `http://127.0.0.1:8000/`, entre com a senha digitada e use dados fictícios. Em outro terminal, confira o serviço:

```bash
curl -fsS http://127.0.0.1:8000/health/live
curl -fsS http://127.0.0.1:8000/health/ready
```

1. Envie **Oi** e confira a identificação da Lia como assistente virtual.
2. Envie **Quero ver fotos do B10 elétrico** e confira a galeria do modelo.
3. Envie **Quanto custa e em quantas parcelas?** e confira o redirecionamento, sem valores ou condições.
4. Use **Nova conversa** para reiniciar a demonstração. Encerre o servidor com `Ctrl+C`.

A execução usa as respostas determinísticas do backend e serve para demonstrar o fluxo. Para avaliar composição com Groq, use configuração privada e orçamento autorizado conforme o [README](../README.md#como-testar-localmente).

## Gates e evidências

```bash
python -m pytest -q
python -m ruff check app tests scripts
python -m compileall -q app tests scripts
git diff --check
```

Na revisão deste checkout, o CLI respondeu à saudação e o smoke HTTP com SQLite temporário confirmou página, OpenAPI, liveness, readiness, login, saudação, três IDs de mídia do B10 elétrico e resposta à pergunta financeira sem valores. O smoke usou TestClient, sem inspeção visual da galeria. Ruff, compileall e diff check passaram. A suíte sem extras de auditoria registrou 572 aprovados, 5 pulados e 1 falha no import de `pymupdf` no teste de integridade do OCR. O extra `knowledge-audit` inclui essa dependência. WhatsApp, Syonet e inferência externa ficaram fora da execução local.
