# GZ MCP — Clínica

Ponte que libera ao MCP os modelos de **configuração** da clínica.

## A fronteira

Decidido em 30/08/2026: o MCP pode ler, criar, editar e excluir o que
**não é registro médico nem dado sensível de paciente**.

| Liberado | Fora |
|---|---|
| catálogo de exames | `gz.clinica.consulta` (SOAP, CID, evolução) |
| procedimentos | `gz.clinica.triagem` (sinais vitais, anamnese) |
| coparticipações e benefícios | `gz.clinica.odontograma` |
| especialidades, tipos, consultórios | `gz.clinica.prescricao`, `atestado` |
| UC e clube de descontos | `gz.clinica.exame` (o PEDIDO de um paciente) |
| recompensas e regras de pontos | `res.partner` de paciente |

**A allowlist é por modelo, não por campo.** Liberar leitura de
`gz.clinica.consulta` liberaria o prontuário inteiro — não há como
pedir "só o não-clínico".

## Semeadura por hook, não por `<record>`

`ai.tool.access` tem `unique(model_id)` — **um registro por modelo**.
Um `<record>` no XML para modelo já configurado pela interface aborta a
instalação com `UniqueViolation`.

Foi o que derrubou o deploy de 30/08/2026, no último passo do
carregamento.

O `post_init_hook`:

- **cria o que falta**;
- **respeita o que existe** — se o administrador restringiu um modelo,
  sobrescrever desfaria a decisão dele sem aviso, e ele descobriria
  quando o MCP escrevesse onde não devia;
- **registra a diferença no log**.

É idempotente: reinstalar não reverte permissão ajustada depois.

## Escrita clínica continua fora

Não é só privacidade. Os fluxos clínicos têm guardas —
`@exige_papel`, lock de horário da agenda, validação de vínculo de
convênio — que o `create_record` genérico não respeita.

Uma ferramenta dedicada seria **mais** segura que o genérico. Ela ainda
não existe, e até existir a escrita clínica fica fora.
