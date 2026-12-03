# Engineering OS — LEAP AI Assistant

Em tarefas com várias disciplinas, use `.agents/skills/engineering-os/SKILL.md` para acompanhar as etapas do início à entrega. Em tarefas de uma disciplina, use a skill da área diretamente. As sete skills estão em `.agents/skills/`, e os contratos dos agentes estão em `.codex/agents/`.

## Responsabilidade por etapa

| Etapa | Skill responsável | Resultado esperado |
| --- | --- | --- |
| Entender o pedido e retomar trabalho | `engineering-os` e, para piloto ou requisito de campo, `fde-delivery` | Escopo, estado atual e critérios observáveis de aceite |
| Definir contratos e implementação | `software-engineering`, com `data-engineering` para dados e persistência | Contratos e mudanças compatíveis com os fluxos existentes |
| Cuidar do comportamento da Lia | `ai-engineering` | Avaliação com casos sintéticos de conversa, factualidade, ferramentas e fallbacks |
| Cuidar da interface | `ui-ux-design` | Verificação dos fluxos, estados, responsividade e acessibilidade |
| Revisar e entregar | `git-quality` e a skill da área alterada | Diff revisado, gates executados e limitações documentadas |

Use apenas as etapas aplicáveis. Em trabalho com várias etapas, mantenha um plano curto com a skill responsável e a evidência esperada para cada etapa. Passe adiante decisões, resultados dos gates e pendências relevantes. A responsabilidade de ponta a ponta fica com o agente que recebeu o pedido, inclusive quando uma etapa exige um especialista.

Preserve alterações locais e a política comercial de pré-vendas. Inspecione somente arquivos relevantes, valide mudanças com gates reais e registre evidências e limitações. Use fixtures sintéticas, sem dados reais de clientes.

Prefira branches e commits focados quando autorizados. Não faça merge, push, deploy ou chamadas reais ao WhatsApp/Syonet sem autorização. Nunca registre credenciais.

Para contexto de produto, arquitetura e execução do MVP, consulte `docs/agent-handoff.md` e `docs/lia-workflow.md`. Os comandos do MVP são referência. Iniciar a Lia, reativar o piloto ou habilitar o WhatsApp exige pedido explícito.

O agente quality_reviewer deve revisar sem editar. Seu contrato não impõe sandbox mais restritivo; revisão com isolamento obrigatório precisa de sessão pai read-only.
