# -*- coding: utf-8 -*-
"""Validação de CPF e CNPJ.

Usa `erpbrasil.base.fiscal.cnpj_cpf`, que é a mesma biblioteca do
`l10n_br_base` da OCA e a referência no Brasil. Ela trata CPF, CNPJ
numérico e o CNPJ alfanumérico que entra em vigor — regras que mudam
com o tempo e que não vale a pena reimplementar aqui para depois
esquecer de atualizar.

Chamamos direto em vez de depender da constraint do `l10n_br_base` por
dois motivos. A constraint pode estar desligada pelo parâmetro
`l10n_br_base.disable_cpf_cnpj_validation`, e ninguém na recepção
saberia. E a mensagem dela é escrita para quem administra o sistema, não
para quem está atendendo um paciente no balcão.
"""
import logging

_logger = logging.getLogger(__name__)

try:
    from erpbrasil.base.fiscal import cnpj_cpf as _cnpj_cpf
except ImportError:  # pragma: no cover
    _cnpj_cpf = None
    _logger.warning(
        "Emissão rápida: erpbrasil.base não encontrado. A validação de "
        "CPF/CNPJ ficará desligada — instale a dependência do "
        "l10n_br_base para reativá-la.")


def gz_documento_digitos(bruto):
    """Só os dígitos, do jeito que a comparação precisa."""
    return "".join(c for c in (bruto or "") if c.isdigit())


def gz_documento_valido(bruto):
    """True se o CPF ou CNPJ tem dígito verificador correto.

    Documento vazio devolve True: identificar o tomador é opcional na
    emissão rápida — recibo de balcão sem CPF é legítimo. O que não pode
    é um documento INFORMADO e errado.

    Sem a biblioteca, devolve True em vez de bloquear. Um módulo que
    recusa todo atendimento por falta de dependência causa mais dano que
    a validação ausente, e o aviso já foi para o log na importação.
    """
    documento = gz_documento_digitos(bruto)
    if not documento:
        return True
    if _cnpj_cpf is None:
        return True
    if len(documento) not in (11, 14):
        return False
    try:
        return bool(_cnpj_cpf.validar(documento))
    except Exception:  # noqa: BLE001
        _logger.warning("Emissão rápida: erro ao validar '%s'", documento,
                        exc_info=True)
        return False
