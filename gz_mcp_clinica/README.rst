GZ MCP — Clínica
================

Ponte que libera ao MCP os modelos de **configuração** da clínica.

A fronteira
-----------

Decidido em 30/08/2026: o MCP pode ler, criar, editar e excluir o que
**não é registro médico nem dado sensível de paciente**.

Liberado: catálogo de exames, procedimentos, especialidades, tipos de
consulta, consultórios, CID-10, coparticipações e benefícios do
convênio, UC, clube de descontos, recompensas e regras de pontos.

Fora: ``gz.clinica.consulta`` (SOAP, CID, evolução),
``gz.clinica.triagem`` (sinais vitais, anamnese),
``gz.clinica.odontograma``, ``gz.clinica.prescricao``,
``gz.clinica.atestado`` e ``gz.clinica.exame`` — este último é o PEDIDO
de um paciente, diferente do catálogo.

A allowlist é por modelo, não por campo. Liberar leitura da consulta
liberaria o prontuário inteiro.

Semeadura por hook, não por record
----------------------------------

``ai.tool.access`` tem ``unique(model_id)`` — um registro por modelo.
Um record no XML para modelo já configurado pela interface aborta a
instalação com UniqueViolation. Foi o que derrubou o deploy de
30/08/2026.

O post_init_hook cria o que falta, respeita o que existe e registra a
diferença no log. É idempotente: reinstalar não reverte permissão
ajustada depois.

Escrita clínica continua fora
-----------------------------

Não é só privacidade. Os fluxos clínicos têm guardas — exige_papel,
lock de horário da agenda, validação de vínculo — que o create_record
genérico não respeita.

Uma ferramenta dedicada seria mais segura que o genérico. Ela ainda não
existe, e até existir a escrita clínica fica fora.
