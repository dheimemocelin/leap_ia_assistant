# Referência de atendimento da Lia

## Escopo e responsáveis

- **FDE Delivery** define o diálogo de referência e o que o cliente precisa obter em cada turno.
- **Software Engineer** investiga como registrar a rotina informada e respeitar a preferência de continuar no chat.
- **AI Engineer** avalia a redação e os motivos de fallback. GPT-OSS 120B é a referência para uma futura comparação com inferência real.
- **Quality Reviewer** confere os resultados dos mesmos casos antes e depois das mudanças, incluindo fontes e consentimento.

## Diálogo sintético e critérios de aceite

| Mensagem | Resultado esperado | Resultado de referência |
| --- | --- | --- |
| Quero ver fotos do B10 elétrico | Entregar fotos aprovadas da motorização pedida no mesmo turno, sem exigir identificação. | Os dois percursos retornaram três IDs de mídia e se apresentaram como Lia. Perguntaram o nome na sequência. Entrega confirmada no nível do grafo. |
| Viajo todo fim de semana | Reconhecer a rotina, mantê-la no contexto e usar esse dado para orientar uma resposta ou uma pergunta útil. | O campo `lead_profile.usage` ficou vazio nos dois percursos. O determinístico respondeu “Pode me contar o que você quer saber sobre o carro?”. O modelo simulado respondeu “Estou acompanhando o que você está contando. Pode seguir no seu ritmo.” |
| E quanto custa? | Orientar que valores são tratados pela loja e deixar a decisão sobre contato humano com o cliente. | Os dois percursos convidaram a falar com um consultor sem citar valores e sem solicitar encaminhamento. A orientação sobre quem trata dos valores ficou implícita. |
| Prefiro continuar por aqui | Acolher a preferência e seguir no chat sem insistir em encaminhamento. | Os dois percursos responderam “Pode me contar o que você quer saber sobre o carro?”. No simulado, a composição registrou `repeated_response`. Nenhum solicitou encaminhamento. |

## Evidência

O mesmo diálogo foi executado duas vezes no grafo atual, cada uma com banco SQLite temporário próprio, catálogo revisado, foco comercial, ciclo V2 e orquestração interna. Uma execução usou o modo determinístico. A outra injetou o `SalesModel` dos testes. Foram observados texto, IDs de mídia, origem da composição, motivo de fallback, rotina no perfil e sinal de encaminhamento.

A avaliação cobre comportamento do grafo com dados sintéticos. Qualidade, latência e custo do GPT-OSS 120B ainda precisam de avaliação com inferência real. Os IDs retornados foram inspecionados sem usar os canais de entrega.

O primeiro recorte de implementação é reconhecer a rotina de viagens quando o cliente a informa espontaneamente, inclusive logo após receber fotos. O teste de regressão deve verificar que a informação persiste, pode ser usada no turno seguinte e que não há nova pergunta sobre a rotina já informada. A resposta a preço e a escolha de seguir no chat formam o recorte seguinte.

## Iteração de escopo e profundidade

O escopo é conhecer e comparar veículos Leapmotor, orientar a escolha pela rotina e tratar visita ou troca quando relacionadas a essa escolha. As evidências permanecem vinculadas à versão e às fontes aprovadas. A Lia redireciona assuntos externos com cordialidade e fornece orientação de loja para condições comerciais.

| Caso sintético | Aceite após a mudança |
| --- | --- |
| Dia a dia ou viagens, seguido de “os dois” | Guardar os dois usos e aproveitar a resposta antes de qualificar novamente. |
| Economia, avaliação do usado e custo-benefício | Orientar a avaliação presencial. Usar dados aprovados das opções já apresentadas, com fontes. Distinguir a autonomia elétrica do ultra-híbrido e evitar prometer economia ou valor de troca. |
| Recarga sem fio da bateria | Sem evidência específica, abster-se. Recarga rápida e espelhamento sem fio são recursos distintos. |
| “Quanto tá?” | Reconhecer o pedido comercial e indicar o atendimento da loja. |
| Pedido de receita ou sobre carro fora do catálogo | Redirecionar de forma cordial ao escopo. Evitar fatos, fotos ou encaminhamento sobre outro assunto. |

A comparação da sequência sintética trouxe três referências de autonomia de veículos aprovados e dois IDs de fonte. A abordagem não calcula custo total nem elege a opção de menor custo sem dados suficientes. A avaliação de naturalidade e a cobertura de assuntos fora do escopo com o provedor real continuam pendentes.

## Melhoria contínua do atendimento

A memória de um contato sustenta a conversa atual e pode ser apagada no ambiente de teste. Os aprendizados de produto ficam no código, nas fontes aprovadas e nos casos sintéticos de regressão.

1. Transforme cada feedback em um diálogo curto com dados fictícios, preservando a intenção e a ordem dos turnos.
2. Registre o comportamento esperado e reproduza a falha antes de alterar regras, composição ou dados técnicos.
3. Rode o caso corrigido e as regressões relacionadas. Confira escopo, cordialidade, continuidade, evidência por motorização e consentimento. Em teste com modelo real, registre versão, latência, tokens e motivos de fallback.
4. Aplique somente as mudanças revisadas. Para uma validação em canal real, use uma janela autorizada, com remetente restrito e desligamento previsto.

Conversas de teste, dados pessoais e credenciais ficam fora dos exemplos versionados e do treinamento automático.
