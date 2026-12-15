# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

Primeira entrada deste arquivo. O histórico anterior a esta versão não é
reconstituído: é a mesma política dos outros módulos (`VERSIONAMENTO.md`
§4).

## 19.0.1.2.0 — 2026-10-16 (upgrade do autoatendimento, onda a4)

MINOR. Sem migração. `security/regras.xml` novo no `data`.

### O que muda para quem usa

- **A secretária do autoatendimento não lê nada do gateway MCP**: 17 regras de grupo
  (`group_conferencia`) negam ferramentas, sessões, logs, conversas do bot, consentimentos,
  chaves, provedores e painéis; cada uma com o par da "equipe" (administrador + os 5 papéis da
  clínica), porque regras de grupo se somam por OU. Antes, por ACL de `base.group_user`, ela lia e
  podia apagar a trilha `ai.tool.log`.
- As ferramentas do autoatendimento no MCP não mudaram.
